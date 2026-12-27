"""Build JSON and an iPhone Shadowrocket adaptation; never export subscription secrets."""
import concurrent.futures
import hashlib
from ipaddress import ip_address, ip_network
import json
import os
from pathlib import Path
import re
import tempfile
import urllib.error
import urllib.request

import yaml

ROOT = Path(__file__).resolve().parents[1]
RAW = 'https://raw.githubusercontent.com'
FASTLY = 'https://fastly.jsdelivr.net/gh'
CDN = 'https://cdn.jsdelivr.net/gh'
DEFAULT_REPO = 'tripper-kevin/clash-config'
REPO = os.environ.get('GITHUB_REPOSITORY', DEFAULT_REPO)
SUPPORTED = {'DOMAIN', 'DOMAIN-SUFFIX', 'DOMAIN-KEYWORD', 'DOMAIN-WILDCARD'}
METACUBEX_REPO = 'MetaCubeX/meta-rules-dat'
AWAVENUE_BASE = f'{FASTLY}/TG-Twilight/AWAvenue-Ads-Rule@main/Filters/AWAvenue-Ads-Rule'
AWAVENUE_MRS_URL = f'{AWAVENUE_BASE}-Clash.mrs'
AWAVENUE_SHADOWROCKET_URL = f'{AWAVENUE_BASE}-Surge-RULE-SET.list'
ANTI_AD_CLASH_URL = 'https://anti-ad.net/clash.yaml'
ANTI_AD_MRS_URLS = (
    'https://anti-ad.net/mihomo.mrs',
    'https://raw.githubusercontent.com/privacy-protection-tools/anti-ad.github.io/master/docs/mihomo.mrs',
    f'{FASTLY}/privacy-protection-tools/anti-ad.github.io@master/docs/mihomo.mrs',
    f'{CDN}/privacy-protection-tools/anti-ad.github.io@master/docs/mihomo.mrs',
)
ANTI_AD_SHADOWROCKET_URL = f'{FASTLY}/privacy-protection-tools/anti-AD@master/anti-ad-surge.txt'
ANTI_AD_MRS_PATH = 'rules/anti-ad.mrs'


def fetch(url):
    request = urllib.request.Request(url, headers={'User-Agent': 'clash-config-sync'})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read().decode('utf-8-sig')
        except urllib.error.HTTPError as error:
            if error.code in (403, 404) or attempt == 2:
                raise
        except OSError:
            if attempt == 2:
                raise


def entries(text):
    return [s.strip() for s in text.splitlines() if s.strip() and not s.lstrip().startswith('#')]


def field(value):
    value = str(value)
    if any(c in value for c in ',\r\n'):
        raise ValueError(f'Unescaped Shadowrocket field: {value!r}')
    return value


def group_line(group, notes):
    kind = group['type']
    if kind not in {'select', 'url-test', 'fallback'}:
        raise ValueError(f'Unsupported group type: {kind}')
    options = [kind, *map(field, group.get('proxies', []))]
    if group.get('include-all') or group.get('filter'):
        def scoped(pattern):
            return '(?i:' + pattern[4:] + ')' if pattern.startswith('(?i)') else '(?:' + pattern + ')'
        pattern = '^(?=.*' + scoped(group.get('filter', '.*')) + ')'
        if group.get('exclude-filter'):
            pattern += '(?!.*' + scoped(group['exclude-filter']) + ')'
        pattern += '.*$'
        re.compile(pattern)
        options.append('policy-regex-filter=' + field(pattern))
    if kind != 'select':
        if 'url' in group:
            options.append('url=' + field(group['url']))
        if 'interval' in group:
            options.append('interval=' + str(int(group['interval'])))
        if 'timeout' in group:
            options.append('timeout=' + format(group['timeout'] / 1000, 'g'))
        if kind == 'url-test' and 'tolerance' in group:
            options.append('tolerance=' + str(int(group['tolerance'])))
    elif group.get('default-selected'):
        options.append('policy-select-name=' + field(group['default-selected']))
    if group.get('hidden'):
        options.append('hidden=1')
    omitted = {k: group[k] for k in ('icon', 'lazy', 'max-failed-times', 'expected-status', 'empty-fallback', 'exclude-type') if k in group}
    if omitted:
        notes.append({'group': group['name'], 'not_translated': omitted})
    return field(group['name']) + ' = ' + ','.join(options)



def geo_category(kind, name):
    return kind, name.lower() if kind == 'GEOIP' else name


def load_geo_source(kind, category):
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_!@-]*', category):
        raise ValueError(f'Invalid {kind} category: {category!r}')
    path = f'geo/{kind.lower()}/classical/{category}.list'
    for mirror in (FASTLY, CDN):
        url = f'{mirror}/{METACUBEX_REPO}@meta/{path}'
        try:
            return url, fetch(url)
        except urllib.error.HTTPError as error:
            if error.code not in (403, 404):
                raise
    # jsDelivr can reject a file when the upstream GitHub archive exceeds its package limit.
    url = f'{RAW}/{METACUBEX_REPO}/meta/{path}'
    try:
        return url, fetch(url)
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
    return None


def resolve_geo_rule(config, parts):
    """Map only official domain MRS providers to the upstream classical list."""
    kind, name = parts[:2]
    if kind in {'GEOSITE', 'GEOIP'}:
        return geo_category(kind, name)
    if kind != 'RULE-SET' or name in {'AWAvenue-Ads', 'anti-ad'}:
        return None
    provider = config.get('rule-providers', {}).get(name)
    if not isinstance(provider, dict) or provider.get('format') != 'mrs':
        return None
    if provider.get('type') != 'http' or provider.get('behavior') != 'domain':
        raise ValueError(f'Unmapped rule provider: {name}')
    url = provider.get('url', '')
    for prefix in (f'{FASTLY}/{METACUBEX_REPO}@meta/', f'{CDN}/{METACUBEX_REPO}@meta/',
                   f'{RAW}/{METACUBEX_REPO}/meta/'):
        if isinstance(url, str) and url.startswith(prefix):
            match = re.fullmatch(r'geo/geosite/([a-zA-Z0-9][a-zA-Z0-9_!@-]*)[.]mrs', url[len(prefix):])
            if match:
                return 'GEOSITE', match[1]
    raise ValueError(f'Unmapped rule provider: {name} (expected a MetaCubeX domain MRS)')


def uses_private_dns(dns):
    return ('rule-set:private' in dns.get('fake-ip-filter', []) or
            'rule-set:private' in dns.get('nameserver-policy', {}))


def load_geo_sources(config):
    categories = {key for rule in config['rules']
                  if (key := resolve_geo_rule(config, [p.strip() for p in rule.split(',')]))}
    if uses_private_dns(config.get('dns') or {}):
        if resolve_geo_rule(config, ['RULE-SET', 'private']) == ('GEOSITE', 'private'):
            categories.add(('GEOSITE', 'private'))

    def load(key):
        try:
            return key, load_geo_source(*key)
        except OSError as error:
            raise ValueError(f'Could not load official {key[0]} {key[1]}: {error}') from error

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        return {key: source for key, source in pool.map(load, sorted(categories)) if source is not None}


def is_domain_rule(row):
    kind, _, value = row.partition(',')
    return kind in SUPPORTED and bool(value) and ',' not in value and not any(c.isspace() for c in value)


def check_geosite(category, url, text):
    rows = entries(text)
    domain_regex_count = 0
    for row in rows:
        if is_domain_rule(row):
            continue
        if row.startswith('DOMAIN-REGEX,') and row.partition(',')[2]:
            domain_regex_count += 1
            continue
        raise ValueError(f'Invalid GEOSITE {category} rule in {url}: {row!r}')
    if len(rows) == domain_regex_count:
        raise ValueError(f'GEOSITE {category} has no ordinary domain rules: {url}')
    return {
        'url': url, 'checked_rule_count': len(rows),
        'checked_sha256': hashlib.sha256(text.encode()).hexdigest(),
    }, domain_regex_count


def validate_native(text, url, *, ip_only=False):
    rows = entries(text)
    kinds = SUPPORTED | {'IP-CIDR', 'IP-CIDR6', 'IP-ASN', 'GEOIP', 'USER-AGENT', 'URL-REGEX'}
    if not rows or any(row.split(',', 1)[0] not in kinds for row in rows):
        raise ValueError(f'Invalid native rule set: {url}')
    if ip_only:
        for row in rows:
            kind, _, cidr = row.partition(',')
            try:
                if kind != 'IP-CIDR' or '/' not in cidr:
                    raise ValueError('Expected an IPv4 or IPv6 IP-CIDR prefix')
                ip_network(cidr)
            except ValueError as error:
                raise ValueError(f'Invalid IP rule in {url}: {row!r}') from error
    return {'url': url, 'checked_rule_count': len(rows),
            'checked_sha256': hashlib.sha256(text.encode()).hexdigest()}


def anti_ad_format(provider):
    """Recognize the upstream rule sets or the documented local conversion."""
    if provider.get('behavior') == 'domain':
        if (provider.get('type'), provider.get('format', 'yaml'), provider.get('url')) == (
                'http', 'yaml', ANTI_AD_CLASH_URL):
            return 'yaml'
        if (provider.get('type'), provider.get('format')) == ('http', 'mrs') and provider.get('url') in ANTI_AD_MRS_URLS:
            return 'mrs'
        if (provider.get('type'), provider.get('format')) == ('file', 'mrs') and provider.get('path') in (
                ANTI_AD_MRS_PATH, './' + ANTI_AD_MRS_PATH):
            return 'mrs'
    raise ValueError('Unmapped rule provider: anti-ad (expected official YAML/MRS or local rules/anti-ad.mrs)')


def local_classical_rules(name, provider, root):
    """Read a same-repository provider as Shadowrocket rule text."""
    url = provider.get('url', '')
    path = None
    source_format = provider.get('format', 'yaml')
    if (provider.get('type'), provider.get('behavior')) == ('http', 'classical'):
        for repo in (REPO, DEFAULT_REPO):
            for prefix in (f'{RAW}/{repo}/main/', f'{FASTLY}/{repo}@main/', f'{CDN}/{repo}@main/'):
                if url.startswith(prefix):
                    path = url.removeprefix(prefix)
    extension = {'yaml': 'yaml', 'text': r'(?:list|txt)'}.get(source_format)
    if not path or not extension or not re.fullmatch(rf'rules/[A-Za-z0-9_-]+\.{extension}', path):
        raise ValueError(f'Unmapped rule provider: {name}')

    source = (root / path).read_bytes()
    body = source.decode('utf-8-sig')
    digest = hashlib.sha256(source).hexdigest()
    if source_format == 'text':
        return body, path, digest

    document = yaml.safe_load(body)
    payload = document.get('payload') if isinstance(document, dict) else None
    if not isinstance(payload, list) or not payload:
        raise ValueError(f'{path}: expected a non-empty payload list')

    for row in payload:
        if not isinstance(row, str) or not is_domain_rule(row):
            raise ValueError(f'{path}: unsupported classical rule: {row!r}')
    return '\n'.join(payload) + '\n', path, digest


def render_rules(config, mapping, policies, report, *, root=ROOT, geo_sources=None):
    geo_sources = geo_sources or {}
    output = []
    seen = set()
    checked = {}
    files = {}
    base = f'{FASTLY}/{REPO}@main'

    def emit(line):
        # Exact duplicates with the same policy cannot change first-match routing.
        if line not in seen:
            seen.add(line)
            output.append(line)

    def publish(filename, body):
        files[filename] = body
        return f'{base}/shadowrocket-rules/{filename}'

    def expand(key, policy, options=()):
        if key not in mapping:
            raise ValueError(f'No official rule set or native mapping for: {key}')
        item = mapping[key]
        if not item.get('urls') and not item.get('rules'):
            raise ValueError(f'Empty mapping: {key}')
        for url in item.get('urls', []):
            if not url.startswith('https://'):
                raise ValueError(f'Expected HTTPS URL: {url}')
            emit(','.join(['RULE-SET', field(url), policy, *options]))
        for rule in item.get('rules', []):
            if not is_domain_rule(rule):
                raise ValueError(f'Invalid supplemental rule: {rule}')
            emit(f'{rule},{policy}')
        report['rule_replacements'].append({'category': key, 'policy': policy, **item})

    parts_list = [[p.strip() for p in rule.split(',')] for rule in config['rules']]
    for original, parts in zip(config['rules'], parts_list):
        kind = parts[0]
        if kind == 'PROCESS-NAME':
            report['skipped_rules'].append({'rule': original, 'reason': 'Windows process rule does not apply to iPhone'})
            continue
        policy = parts[1] if kind == 'MATCH' else parts[2]
        if policy not in policies:
            raise ValueError(f'Undefined policy: {policy}')
        geo = resolve_geo_rule(config, parts)
        if geo:
            is_mrs = kind == 'RULE-SET'
            if is_mrs and len(parts) != 3:
                raise ValueError(f'Unsupported domain MRS options: {original}')
            kind, category = geo
            key = 'geoip:' + category if kind == 'GEOIP' else category
            source = geo_sources.get((kind, category))
            ip_only = kind == 'GEOIP' and (source is not None or mapping.get(key, {}).get('ip_only'))
            options = parts[3:] if ip_only else []
            if any(option != 'no-resolve' for option in options):
                raise ValueError(f'Unsupported Shadowrocket IP rule option: {original}')
            if source is None:
                expand(key, policy, options)
                continue
            source_url, body = source
            mirrored = source_url.startswith(RAW + '/')
            url = publish(f'{kind.lower()}-{category}.list', body) if mirrored else source_url
            if kind == 'GEOIP':
                verified = validate_native(body, url, ip_only=True)
                domain_regex_count = 0
            else:
                verified, domain_regex_count = check_geosite(category, url, body)
            checked[url] = verified
            emit(','.join(['RULE-SET', field(url), policy, *options]))
            report['rule_replacements'].append({
                'category': key, 'policy': policy, 'source_url': source_url,
                **({'provider': parts[1], 'source_format': 'mrs'} if is_mrs else {}),
                'urls': [url], 'source_rule_count': verified['checked_rule_count'],
                'source_sha256': verified['checked_sha256'],
                'rendered_as': 'mirror' if mirrored else 'remote',
                **({'domain_regex_count': domain_regex_count} if domain_regex_count else {}),
            })
        elif kind == 'RULE-SET':
            name = parts[1]
            provider = config.get('rule-providers', {}).get(name)
            if not isinstance(provider, dict):
                raise ValueError(f'Undefined rule provider: {name}')
            if name in {'AWAvenue-Ads', 'anti-ad'}:
                if name == 'AWAvenue-Ads':
                    if (provider.get('type'), provider.get('behavior'), provider.get('format'),
                            provider.get('url')) != ('http', 'domain', 'mrs', AWAVENUE_MRS_URL):
                        raise ValueError(f'Unmapped rule provider: {name}')
                    source_format, text_url = 'mrs', AWAVENUE_SHADOWROCKET_URL
                else:
                    source_format, text_url = anti_ad_format(provider), ANTI_AD_SHADOWROCKET_URL
                emit(f'RULE-SET,{text_url},{policy}')
                if source_format == 'mrs':
                    report['rule_replacements'].append({
                        'category': 'rule-set:' + name, 'policy': policy, 'source_format': source_format,
                        **({'source_url': provider['url']} if provider['type'] == 'http'
                           else {'source_path': provider['path']}),
                        'urls': [text_url],
                        'note': 'Shadowrocket uses the upstream text list; the MRS is not read or bundled.',
                    })
            else:
                body, path, digest = local_classical_rules(name, provider, root)
                if path.endswith('.yaml'):
                    url = publish(f'local-{Path(path).stem}.list', body)
                else:
                    url = f'{base}/{path}'
                checked[url] = validate_native(body, url)
                emit(f'RULE-SET,{field(url)},{policy}')
                report['rule_replacements'].append({
                    'category': 'rule-set:' + name, 'policy': policy, 'source_path': path,
                    'source_rule_count': checked[url]['checked_rule_count'], 'source_sha256': digest,
                    'urls': [url],
                })
        elif kind == 'MATCH':
            emit(f'FINAL,{policy}')
        elif kind in SUPPORTED | {'IP-CIDR', 'IP-CIDR6'}:
            emit(original)
        else:
            raise ValueError(f'Unsupported rule: {original}')
    if sum(p[0] == 'MATCH' for p in parts_list) != 1 or parts_list[-1][0] != 'MATCH':
        raise ValueError('Expected exactly one final MATCH rule')
    return output, checked, files


def host_domain(name):
    """Accept literal DNS labels, never interpolate arbitrary config syntax."""
    return (isinstance(name, str) and len(name) <= 253
            and all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', label)
                    for label in name.split('.')))


def render_hosts(config, report):
    """Convert verified Host forms and report every unsupported source entry."""
    hosts = config.get('hosts', {})
    if not isinstance(hosts, dict):
        raise ValueError('hosts must be a mapping')
    converted, skipped = [], []
    report['host_conversions'] = converted
    report['skipped_hosts'] = skipped
    host_lines, reject_rules = [], []
    enabled = config.get('dns', {}).get('use-hosts', True)
    seen = set()
    for name, value in hosts.items():
        if not isinstance(name, str):
            raise ValueError(f'Invalid hosts key: {name!r}')
        prefix = name[:2] if name.startswith(('+.', '*.')) else ''
        domain = name.removeprefix(prefix).lower()
        if not host_domain(domain):
            raise ValueError(f'Invalid hosts domain: {name!r}')
        key = prefix + domain
        if key in seen:
            raise ValueError(f'Duplicate hosts domain: {name!r}')
        seen.add(key)
        values = value if isinstance(value, list) else [value]
        if not values or any(not isinstance(v, str) or not v for v in values):
            raise ValueError(f'Invalid hosts value for {name!r}: {value!r}')
        addresses = []
        for item in values:
            try:
                address = ip_address(item)
                if getattr(address, 'scope_id', None) is not None:
                    raise ValueError('Scoped IPv6 addresses are not supported')
                addresses.append(address)
            except ValueError:
                if not host_domain(item):
                    raise ValueError(f'Invalid hosts target for {name!r}: {item!r}')
                addresses.append(None)
        item = {'host': name, 'value': value}
        if enabled is False:
            reason = 'Mihomo dns.use-hosts is disabled.'
        elif prefix == '*.':
            reason = 'Mihomo wildcard matching is not assumed equivalent to Shadowrocket matching.'
        elif all(addr is not None and addr.is_unspecified for addr in addresses):
            # Explicit deny, rather than relying on DNS sinkholes or wildcard Host behavior.
            kind = 'DOMAIN-SUFFIX' if prefix == '+.' else 'DOMAIN'
            rule = f'{kind},{domain},REJECT'
            reject_rules.append(rule)
            converted.append({**item, 'type': 'reject_rule', 'output': rule})
            continue
        elif any(addr is None for addr in addresses):
            reason = 'Domain aliases (CNAME) are not exported until equivalent Shadowrocket syntax is verified; no IP is pinned.'
        elif prefix:
            reason = 'Non-block wildcard/suffix Host mappings are not exported without verified matching semantics.'
        elif len(addresses) != 1:
            reason = 'Multiple-address Host syntax and selection semantics are not verified.'
        else:
            line = f'{domain} = {addresses[0]}'
            host_lines.append(line)
            converted.append({**item, 'type': 'host', 'output': line})
            continue
        skipped.append({**item, 'reason': reason})

    # A suffix rejection must not accidentally override a more specific Host exception.
    # Validate overlaps before publishing rather than silently blocking the exception.
    blocking_hosts = {item['host'] for item in converted if item['type'] == 'reject_rule'}
    for name in blocking_hosts:
        if not name.startswith('+.'):
            continue
        suffix = name[2:].lower()
        for other in hosts:
            if other in blocking_hosts:
                continue
            domain = other.removeprefix('+.').removeprefix('*.').lower()
            if domain == suffix or domain.endswith('.' + suffix):
                raise ValueError(f'Overlapping hosts mappings: {name!r} and {other!r}; review before exporting rejection')
    return host_lines, reject_rules


def dns_servers(value):
    """Accept plain IPs, system and public DoH URLs without Mihomo routing options."""
    servers = []
    for item in value if isinstance(value, list) else [value]:
        if not isinstance(item, str) or not item or re.search(r'[\s,#;@]', item):
            raise ValueError('Invalid DNS server or unsupported Mihomo DNS options')
        if item != 'system' and not re.fullmatch(r'https://[a-zA-Z0-9.-]+(?::\d+)?(?:/[^?]*)?', item):
            ip_address(item)
        servers.append(item)
    return servers


def dns_domains(name):
    if not isinstance(name, str):
        return []
    suffix = name.startswith('+.')
    root = name[2:] if suffix or name.startswith('*.') else name
    if not host_domain(root):
        return []
    return [root, '*.' + root] if suffix else [name]


# Only the two foreign resolvers in this template use Shadowrocket DNS-over-PROXY.
# Do not forward arbitrary Mihomo URL fragments or apply this to node lookups.
FOREIGN_DOH = {'https://1.1.1.1/dns-query', 'https://8.8.8.8/dns-query'}


def private_dns_domains(config, geo_sources, skipped):
    if resolve_geo_rule(config, ['RULE-SET', 'private']) != ('GEOSITE', 'private'):
        return []
    source = geo_sources.get(('GEOSITE', 'private'))
    if not source:
        raise ValueError('Missing private DNS list for Shadowrocket')
    url, body = source
    check_geosite('private', url, body)
    domains = []
    for row in entries(body):
        kind, _, name = row.partition(',')
        if kind not in ('DOMAIN', 'DOMAIN-SUFFIX'):
            skipped.append(f'private DNS: {row}')
            continue
        if not host_domain(name):
            raise ValueError(f'Invalid private DNS domain: {name!r}')
        domains.append(name)
        if kind == 'DOMAIN-SUFFIX':
            domains.append('*.' + name)
    if not domains:
        raise ValueError('No usable private DNS domains')
    return list(dict.fromkeys(domains))


def render_dns(config, report, host_lines, *, geo_sources=None):
    dns = config.get('dns', {})
    skipped = report['dns_not_translated'] = []
    if not dns or dns.get('enable') is False:
        if dns:
            skipped.append('dns.enable=false (client DNS defaults apply)')
        return []
    general = []
    notes = report.setdefault('dns_approximations', [])
    private = []
    if uses_private_dns(dns):
        private = private_dns_domains(config, geo_sources or {}, skipped)
        if private:
            notes.append(f'Expanded {len(private)} private DNS patterns from the classical list.')
    server_keys = {'nameserver': 'dns-server', 'fallback': 'fallback-dns-server',
                   'proxy-server-nameserver': 'proxy-dns-server'}
    for key, target in server_keys.items():
        if dns.get(key):
            servers = dns_servers(dns[key])
            if key == 'nameserver' and dns.get('respect-rules') is True and set(servers) == FOREIGN_DOH:
                servers = [server + '#proxy' for server in servers]
                notes.append('Foreign DoH uses the default Shadowrocket proxy, not per-IP Mihomo groups.')
                if not dns.get('fallback'):
                    # Omitting the backup can let Shadowrocket retry via system DNS.
                    general.append('fallback-dns-server = ' + servers[-1])
                    notes.append('Shadowrocket retries the last foreign DoH via #proxy as its explicit backup.')
            general.append(target + ' = ' + ','.join(servers))
    if 'ipv6' in dns:
        if not isinstance(dns['ipv6'], bool):
            raise ValueError('dns.ipv6 must be boolean')
        general.append('ipv6 = ' + str(dns['ipv6']).lower())
    if dns.get('direct-nameserver'):
        direct = dns_servers(dns['direct-nameserver'])
        if direct == ['system']:
            general.append('dns-direct-system = true')
        else:
            general.append('dns-direct-system = false')
            general.append('direct-dns-server = ' + ','.join(direct))

    real = []
    if (dns.get('enhanced-mode') == 'fake-ip'
            and dns.get('fake-ip-filter-mode', 'blacklist') == 'blacklist'):
        for item in dns.get('fake-ip-filter', []):
            if item == 'rule-set:private':
                domains = private
            elif (item == 'rule-set:oc-cn-domain' and
                  resolve_geo_rule(config, ['RULE-SET', 'oc-cn-domain']) == ('GEOSITE', 'cn')):
                domains = ['*.cn', 'qq.com', '*.qq.com']
                notes.append('always-real-ip approximates oc-cn-domain with *.cn, qq.com and *.qq.com.')
            else:
                domains = dns_domains(item)
            if not domains:
                skipped.append(f'fake-ip-filter: {item}')
            real.extend(domains)
        if real:
            general.append('always-real-ip = ' + ','.join(dict.fromkeys(real)))
    elif dns.get('fake-ip-filter'):
        skipped.append('fake-ip-filter (requires fake-ip blacklist mode)')

    occupied = {line.split(' = ')[0].lower() for line in host_lines}
    for name, value in dns.get('nameserver-policy', {}).items():
        domains = private if name == 'rule-set:private' else dns_domains(name)
        if (name == 'rule-set:oc-cn-domain' and value == dns.get('direct-nameserver')
                and 'RULE-SET,oc-cn-domain,DIRECT' in config.get('rules', [])):
            notes.append('CN domains rely on DIRECT domain routing and direct-dns-server instead of a DNS policy.')
            continue
        servers = value if isinstance(value, list) else [value]
        server = servers[0] if len(servers) == 1 else None
        if server != 'system':
            try:
                server = str(ip_address(str(server)))
            except ValueError:
                server = None
        if not domains or not server:
            skipped.append(f'nameserver-policy: {name} (requires a domain and system or one IP)')
            continue
        for domain in domains:
            if domain.lower() in occupied:
                skipped.append(f'nameserver-policy: {domain} (existing Host takes precedence)')
                continue
            host_lines.append(f'{domain} = server:{server}')
            occupied.add(domain.lower())
    handled = {*server_keys, 'enable', 'ipv6', 'direct-nameserver', 'nameserver-policy',
               'use-hosts', 'fake-ip-filter', 'fake-ip-filter-mode'}
    skipped.extend(sorted(set(dns) - handled))
    return general


def conversion_summary(config, report, general):
    manual, approximate, unverified = [], list(report.get('dns_approximations', [])), []
    if any(p.get('interval') for p in config.get('rule-providers', {}).values()):
        manual.append('Set the configuration update interval in Shadowrocket. Per-provider schedules are not exported.')
    if config.get('geo-auto-update'):
        manual.append('Configure GeoLite2 updates in the app. This does not update Mihomo databases.')
    if any(line.startswith('always-real-ip =') for line in general):
        approximate.append('always-real-ip covers supported domain exclusions, not the Mihomo address pools.')
    if any(rule.get('source_format') == 'mrs' for rule in report['rule_replacements']):
        approximate.append('Text rule lists replace MRS files. Matching may differ.')
    if any(item['type'] != 'host' for item in report['host_conversions']):
        approximate.append('Blocked hosts use REJECT instead of a DNS sinkhole.')
    if any(line.startswith('fallback-dns-server = ') and '#proxy' in line for line in general):
        unverified.append('Confirm fallback DNS-over-PROXY behavior on the target version of Shadowrocket.')
    if 'prefer-h3' in report['dns_not_translated']:
        unverified.append('prefer-h3 has no verified equivalent. DoH URLs are unchanged.')
    if report['skipped_hosts']:
        unverified.append('See skipped_hosts for Host mappings without a verified equivalent.')
    if report['group_differences']:
        unverified.append('See group_differences for group options without a verified equivalent.')
    if report['dns_not_translated']:
        unverified.append('See dns_not_translated for DNS options and patterns not exported.')
    return {'manual': manual, 'approximate': approximate, 'unverified': unverified}


def build():
    source = (ROOT / 'Merge.yaml').read_bytes()
    config = yaml.safe_load(source.decode('utf-8-sig'))
    if not isinstance(config, dict):
        raise ValueError('Merge.yaml must be a mapping')
    mapping = json.loads((ROOT / 'scripts/shadowrocket-rule-map.json').read_text(encoding='utf-8'))
    report = {'source_sha256': hashlib.sha256(source).hexdigest(),
              'skipped_rules': [], 'group_differences': [], 'rule_replacements': [], 'checked_sources': [],
              'notes': [
                  'MetaCubeX domain MRS, GEOSITE and GEOIP use the official classical lists by category; missing categories use the explicit mappings.',
                  'Official files use Fastly first and cdn.jsdelivr.net second; files managed by neither CDN are mirrored unchanged into shadowrocket-rules.',
                  'Official lists can contain DOMAIN-REGEX entries. domain_regex_count records those entries, whose support in Shadowrocket is unverified.',
                  'IP-only GEOIP mappings reference remote lists with the original no-resolve option on RULE-SET.',
                  'Local classical text providers are linked directly; local classical YAML providers are published as separate text lists.',
                  'DNS follows Merge.yaml where supported. always-real-ip approximates fake-ip exclusions. DNS RCODE responses are not generated.',
                  'Host sinkholes are converted to first-match reject rules; literal single-IP mappings use [Host]. Unsupported mappings are listed in skipped_hosts.',
                  'Import node subscriptions separately. Client-specific group differences are listed below.',
                  'Remote rule URLs update independently; on-device loading and routing have not been tested.',
              ]}
    groups = config['proxy-groups']
    names = {g['name'] for g in groups}
    if len(names) != len(groups):
        raise ValueError('Duplicate group name')
    policies = names | {'DIRECT', 'REJECT', 'PROXY'}
    for group in groups:
        for policy in group.get('proxies', []):
            if policy not in policies:
                raise ValueError(f'Explicit node {policy!r} needs a subscription mapping')
    host_lines, host_rules = render_hosts(config, report)
    has_fixed_hosts = bool(host_lines)
    geo_sources = load_geo_sources(config)
    general = render_dns(config, report, host_lines, geo_sources=geo_sources)
    report['unmapped_top_level'] = sorted(set(config) - {'dns', 'hosts', 'proxy-groups', 'rules', 'rule-providers'})
    report['notes'].append('Provider refresh intervals and caches are managed by Shadowrocket.')
    rules, checked, rule_files = render_rules(config, mapping, policies, report, root=ROOT, geo_sources=geo_sources)
    rules = list(dict.fromkeys([*host_rules, *rules]))
    urls = sorted({r.split(',')[1] for r in rules if r.startswith('RULE-SET,')})
    ip_urls = {url for item in mapping.values() if item.get('ip_only') for url in item['urls']}
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(fetch, url): url for url in urls if url not in checked}
        for future in concurrent.futures.as_completed(futures):
            url = futures[future]
            checked[url] = validate_native(future.result(), url, ip_only=url in ip_urls)
            print(f'Checked {len(checked)}/{len(urls)} remote rule sets', flush=True)
    report['checked_sources'] = [checked[url] for url in urls]
    base = f'{FASTLY}/{REPO}@main'
    output = ['# Generated from Merge.yaml using official MetaCubeX rule sets and local mappings.',
              '[General]', *general,
              f'update-url = {base}/Shadowrocket.conf']
    if has_fixed_hosts:
        output.append('use-local-host-item-for-proxy = true')
    output += ['', '[Proxy Group]']
    output += [group_line(g, report['group_differences']) for g in groups]
    output += ['', '[Rule]', *rules]
    if host_lines:
        output += ['', '[Host]', *host_lines]
    report['conversion_summary'] = conversion_summary(config, report, general)
    with tempfile.TemporaryDirectory(prefix='.sync-', dir=ROOT) as temp:
        stage = Path(temp)
        (stage / 'Merge.json').write_text(json.dumps(config, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8', newline='\n')
        (stage / 'Shadowrocket.conf').write_text('\n'.join(output) + '\n', encoding='utf-8', newline='\n')
        (stage / 'conversion-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
        for name, body in rule_files.items():
            (stage / name).write_text(body, encoding='utf-8', newline='\n')
        rule_dir = ROOT / 'shadowrocket-rules'
        rule_dir.mkdir(exist_ok=True)
        for name in rule_files:
            (stage / name).replace(rule_dir / name)
        for name in ('Merge.json', 'Shadowrocket.conf', 'conversion-report.json'):
            (stage / name).replace(ROOT / name)
    print(f'Generated {len(groups)} groups, {len(report["rule_replacements"])} mappings, {len(urls)} remote sources; skipped {len(report["skipped_rules"])} platform-specific rules; converted {len(report["host_conversions"])} hosts, skipped {len(report["skipped_hosts"])} hosts.')


if __name__ == '__main__':
    build()
