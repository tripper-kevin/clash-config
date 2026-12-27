import hashlib
import importlib.util
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import yaml

spec = importlib.util.spec_from_file_location('sync', Path(__file__).resolve().parents[1] / 'scripts/sync_configs.py')
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)


class ConversionTests(unittest.TestCase):
    def report(self):
        return {'rule_replacements': [], 'skipped_rules': []}

    def test_pcdn_hosts_convert_and_report_alias(self):
        config = {'hosts': {
            'services.googleapis.cn': 'services.googleapis.com',
            '+.mcdn.bilivideo.com': ['0.0.0.0'],
            '+.mcdn.bilivideo.cn': ['0.0.0.0'],
            '+.edge.mountaintoys.cn': ['0.0.0.0'],
            '+.h2.smtcdns.net': ['0.0.0.0'],
        }}
        report = {}
        lines, rules = sync.render_hosts(config, report)
        expected = [
            'DOMAIN-SUFFIX,mcdn.bilivideo.com,REJECT',
            'DOMAIN-SUFFIX,mcdn.bilivideo.cn,REJECT',
            'DOMAIN-SUFFIX,edge.mountaintoys.cn,REJECT',
            'DOMAIN-SUFFIX,h2.smtcdns.net,REJECT',
        ]
        self.assertEqual(lines, [])
        self.assertEqual(rules, expected)
        self.assertEqual([item['output'] for item in report['host_conversions']], expected)
        self.assertEqual(len(report['skipped_hosts']), 1)
        self.assertEqual(report['skipped_hosts'][0]['host'], 'services.googleapis.cn')
        self.assertEqual(report['skipped_hosts'][0]['value'], 'services.googleapis.com')
        self.assertIn('CNAME', report['skipped_hosts'][0]['reason'])

    def test_host_rendering_for_single_addresses_and_explicit_skips(self):
        config = {'hosts': {
            'v4.example.org': '192.0.2.5',
            'v6.example.org': ['2001:db8::2'],
            'blocked.example.org': ['0.0.0.0', '::'],
            '+.blocked.test': '::',
            '*.unverified.test': '0.0.0.0',
            '+.mapped.test': '192.0.2.5',
            'multi.example.org': ['192.0.2.5', '192.0.2.6'],
            'alias.example.org': ['target.example.org'],
        }}
        report = {}
        lines, rules = sync.render_hosts(config, report)
        self.assertEqual(lines, ['v4.example.org = 192.0.2.5', 'v6.example.org = 2001:db8::2'])
        self.assertEqual(rules, ['DOMAIN,blocked.example.org,REJECT', 'DOMAIN-SUFFIX,blocked.test,REJECT'])
        self.assertEqual({item['host'] for item in report['skipped_hosts']},
                         {'*.unverified.test', '+.mapped.test', 'multi.example.org', 'alias.example.org'})
        self.assertEqual(len(report['host_conversions']) + len(report['skipped_hosts']), len(config['hosts']))

    def test_host_invalid_or_overlapping_mappings_fail(self):
        for hosts in ([], {'bad,domain': '0.0.0.0'}, {'good.test': []},
                      {'good.test': ['127.0.0.1\n[Rule]']},
                      {'+.example.org': '0.0.0.0', 'allowed.example.org': '192.0.2.5'},
                      {'EXAMPLE.ORG': '0.0.0.0', 'example.org': '192.0.2.1'}):
            with self.subTest(hosts=hosts), self.assertRaises(ValueError):
                sync.render_hosts({'hosts': hosts}, {})
        report = {}
        self.assertEqual(sync.render_hosts({'dns': {'use-hosts': False},
                                           'hosts': {'blocked.test': '0.0.0.0'}}, report), ([], []))
        self.assertEqual(len(report['skipped_hosts']), 1)
        self.assertEqual(sync.render_hosts({}, {}), ([], []))

    def test_build_exports_hosts_and_prioritizes_blocking_rules(self):
        config = {'proxy-groups': [], 'dns': {'use-hosts': True}, 'hosts': {
            '+.blocked.test': ['0.0.0.0'],
            'fixed.test': '192.0.2.5',
            'alias.test': 'target.test',
        }, 'rules': ['DOMAIN-SUFFIX,blocked.test,DIRECT', 'MATCH,DIRECT']}
        with TemporaryDirectory() as workdir:
            root = Path(workdir)
            (root / 'scripts').mkdir()
            (root / 'scripts/shadowrocket-rule-map.json').write_text('{}')
            (root / 'Merge.yaml').write_text(yaml.safe_dump(config))
            with patch.object(sync, 'ROOT', root):
                sync.build()
            output = (root / 'Shadowrocket.conf').read_text()
            self.assertNotIn('dns-server =', output)
            self.assertIn('use-local-host-item-for-proxy = true', output)
            self.assertIn('[Rule]\nDOMAIN-SUFFIX,blocked.test,REJECT\nDOMAIN-SUFFIX,blocked.test,DIRECT\nFINAL,DIRECT', output)
            self.assertIn('[Host]\nfixed.test = 192.0.2.5', output)
            self.assertNotIn('alias.test', output)
            self.assertEqual(json.loads((root / 'Merge.json').read_text())['hosts'], config['hosts'])
            report = json.loads((root / 'conversion-report.json').read_text())
            self.assertTrue(report['conversion_summary']['approximate'])
            self.assertTrue(report['conversion_summary']['unverified'])
            self.assertEqual(len(report['host_conversions']), 2)
            self.assertEqual(len(report['skipped_hosts']), 1)

    def test_dns_from_yaml(self):
        dns = {'nameserver': ['https://resolver.test/query', '192.0.2.2'],
               'fallback': ['system'], 'ipv6': False, 'direct-nameserver': ['system'],
               'enhanced-mode': 'fake-ip',
               'fake-ip-filter': ['+.campus.test', 'login.test', 'rule-set:ads'],
               'nameserver-policy': {'+.campus.test': ['system'], 'login.test': 'system',
                                     'lan.test': '192.0.2.1', 'rule-set:ads': 'rcode://name_error'}}
        report, hosts = {}, []
        lines = sync.render_dns({'dns': dns}, report, hosts)
        self.assertEqual(lines, ['dns-server = https://resolver.test/query,192.0.2.2',
                                 'fallback-dns-server = system', 'ipv6 = false',
                                 'dns-direct-system = true',
                                 'always-real-ip = campus.test,*.campus.test,login.test'])
        self.assertEqual(hosts, ['campus.test = server:system', '*.campus.test = server:system',
                                 'login.test = server:system', 'lan.test = server:192.0.2.1'])
        self.assertEqual(sum('rule-set:ads' in x for x in report['dns_not_translated']), 2)

    def test_separate_proxy_and_direct_resolvers(self):
        dns = {'proxy-server-nameserver': ['https://node.test/query', '192.0.2.1'],
               'direct-nameserver': ['192.0.2.2', 'https://local.test/query'], 'prefer-h3': False}
        report = {}
        self.assertEqual(sync.render_dns({'dns': dns}, report, []), [
            'proxy-dns-server = https://node.test/query,192.0.2.1', 'dns-direct-system = false',
            'direct-dns-server = 192.0.2.2,https://local.test/query'])
        self.assertEqual(report['dns_not_translated'], ['prefer-h3'])
        for key in ('proxy-server-nameserver', 'direct-nameserver'):
            with self.assertRaises(ValueError):
                sync.render_dns({'dns': {key: 'system\n[Rule]'}}, {}, [])

    def test_template_dns_matches_shadowrocket_policy(self):
        config = yaml.safe_load((sync.ROOT / 'Merge.yaml').read_text(encoding='utf-8'))
        dns = config['dns']
        self.assertFalse({'listen', 'fallback', 'fallback-filter', 'fallback-lazy-query'} & dns.keys())
        self.assertTrue(dns['direct-nameserver-follow-policy'])
        self.assertEqual(dns['default-nameserver'], ['223.5.5.5', '119.29.29.29'])
        self.assertEqual(dns['nameserver-policy']['rule-set:oc-cn-domain'], dns['default-nameserver'])
        self.assertEqual(dns['direct-nameserver'], dns['proxy-server-nameserver'])
        before = json.dumps(config)
        sources = {('GEOSITE', 'private'): ('https://test.test/private.list',
                   'DOMAIN,router.test\nDOMAIN-SUFFIX,lan\nDOMAIN-REGEX,^[a-z]+$\n')}
        hosts, report = [], {}
        general = sync.render_dns(config, report, hosts, geo_sources=sources)
        self.assertEqual(json.dumps(config), before)
        self.assertIn('dns-server = https://1.1.1.1/dns-query#proxy,https://8.8.8.8/dns-query#proxy', general)
        self.assertIn('fallback-dns-server = https://8.8.8.8/dns-query#proxy', general)
        self.assertIn('dns-direct-system = false', general)
        for key in ('direct-dns-server', 'proxy-dns-server'):
            self.assertIn(key + ' = https://dns.alidns.com/dns-query,https://doh.pub/dns-query', general)
        self.assertTrue(any(x.startswith('nameserver-policy: rule-set:oc-cn-domain ')
                            for x in report['dns_not_translated']))
        real = next(line for line in general if line.startswith('always-real-ip = '))
        self.assertEqual(set(real.split(' = ')[1].split(',')), {
            'router.test', 'lan', '*.lan', '*.cn', 'qq.com', '*.qq.com',
            'msftconnecttest.com', '*.msftconnecttest.com',
            'msftncsi.com', '*.msftncsi.com',
            'connectivitycheck.gstatic.com', 'connectivitycheck.android.com',
            'captive.apple.com', 'starseek.site', '*.starseek.site'})
        for name in ['router.test', 'lan', '*.lan', 'tsinghua.edu.cn', '*.tsinghua.edu.cn',
                     'starseek.site', '*.starseek.site', 'captive.apple.com']:
            self.assertIn(name + ' = server:system', hosts)
        self.assertNotIn('* = server:system', hosts)
        self.assertNotIn('*.cn = server:system', hosts)
        self.assertTrue(any('DOMAIN-REGEX' in x for x in report['dns_not_translated']))
        self.assertTrue(any('anti-ad' in x for x in report['dns_not_translated']))
        self.assertTrue(any('oc-cn-domain' in x for x in report['dns_approximations']))

    def test_private_dns_reuses_download_and_preserves_fixed_hosts(self):
        config = yaml.safe_load((sync.ROOT / 'Merge.yaml').read_text(encoding='utf-8'))
        config['rules'] = ['RULE-SET,private,DIRECT', 'MATCH,DIRECT']
        with patch.object(sync, 'fetch', return_value='DOMAIN-SUFFIX,lan\nDOMAIN,router.lan\n') as fetch:
            sources = sync.load_geo_sources(config)
            hosts = ['router.lan = 192.0.2.20']
            sync.render_dns(config, {}, hosts, geo_sources=sources)
            fetch.assert_called_once()
        self.assertNotIn('router.lan = server:system', hosts)
        self.assertIn('*.lan = server:system', hosts)
        for bad in ({}, {('GEOSITE', 'private'): ('test', 'DOMAIN,sample;bad')}):
            with self.assertRaises(ValueError):
                sync.render_dns(config, {}, [], geo_sources=bad)

    def test_explicit_backup_and_unrelated_doh_are_preserved(self):
        dns = {'nameserver': ['https://resolver.test/dns-query'], 'respect-rules': True,
               'fallback': ['https://backup.test/query']}
        self.assertEqual(sync.render_dns({'dns': dns}, {}, []), [
            'dns-server = https://resolver.test/dns-query', 'fallback-dns-server = https://backup.test/query'])
        dns['nameserver'] = sorted(sync.FOREIGN_DOH)
        lines = sync.render_dns({'dns': dns}, {}, [])
        self.assertEqual([s for s in lines if s.startswith('fallback-')], [
            'fallback-dns-server = https://backup.test/query'])

    def test_dns_omissions_and_conflicts(self):
        self.assertEqual(sync.render_dns({}, {}, []), [])
        self.assertEqual(sync.render_dns({'dns': {'enable': False, 'nameserver': ['system']}}, {}, []), [])
        hosts = ['login.test = 192.0.2.1']
        dns = {'nameserver-policy': {'login.test': 'system'}, 'enhanced-mode': 'fake-ip',
               'fake-ip-filter-mode': 'whitelist', 'fake-ip-filter': ['+.campus.test']}
        report = {}
        self.assertEqual(sync.render_dns({'dns': dns}, report, hosts), [])
        self.assertEqual(hosts, ['login.test = 192.0.2.1'])
        self.assertTrue(any('login.test' in x for x in report['dns_not_translated']))
        for bad in ['system\n[Rule]', 'https://dns.test/query#PROXY', 'system,1.1.1.1']:
            with self.assertRaises(ValueError):
                sync.render_dns({'dns': {'nameserver': [bad]}}, {}, [])

    def test_regex_and_timeout(self):
        group = {'name': '香港', 'type': 'url-test', 'include-all': True,
                 'filter': '(?i)(香港|HK)', 'exclude-filter': '(?i)过期|0\\.5倍',
                 'timeout': 5000, 'interval': 300}
        line = sync.group_line(group, [])
        pattern = line.split('policy-regex-filter=')[1].split(',')[0]
        self.assertTrue(re.search(pattern, 'hk 01'))
        self.assertFalse(re.search(pattern, '香港 过期'))
        self.assertFalse(re.search(pattern, '香港 0.5倍'))
        self.assertFalse(re.search(pattern, '日本 01'))
        self.assertIn('timeout=5', line.split(','))
        self.assertNotIn('tolerance=', line)
        self.assertNotIn('url=', line)

    def test_exact_dig_bdurl_allowlist_precedes_anti_ad(self):
        config = yaml.safe_load((sync.ROOT / 'Merge.yaml').read_text(encoding='utf-8'))
        dns = config['dns']
        policy = dns['nameserver-policy']
        self.assertEqual([key for key in policy if 'bdurl.net' in key], ['dig.bdurl.net'])
        self.assertLess(list(policy).index('dig.bdurl.net'), list(policy).index('rule-set:anti-ad'))
        self.assertEqual(policy['dig.bdurl.net'], dns['default-nameserver'])
        self.assertEqual(policy['rule-set:anti-ad'], 'rcode://name_error')
        self.assertIn('rule-set:anti-ad', dns['fake-ip-filter'])
        rules = config['rules']
        self.assertEqual([r for r in rules if 'bdurl.net' in r], ['DOMAIN,dig.bdurl.net,DIRECT'])
        self.assertLess(rules.index('DOMAIN,dig.bdurl.net,DIRECT'), rules.index('RULE-SET,anti-ad,REJECT'))

    def test_full_configuration_preserves_policy_and_order(self):
        config = yaml.safe_load((sync.ROOT / 'Merge.yaml').read_text(encoding='utf-8'))
        mapping = json.loads((sync.ROOT / 'scripts/shadowrocket-rule-map.json').read_text(encoding='utf-8'))
        policies = {g['name'] for g in config['proxy-groups']} | {'DIRECT', 'REJECT', 'PROXY'}
        report = self.report()
        sources = {}
        for rule in config['rules']:
            kind, name, *_ = rule.split(',')
            if kind == 'RULE-SET' and name not in {'anti-ad', 'academic-tools'}:
                kind, name = 'GEOSITE', 'cn' if name == 'oc-cn-domain' else name
            if kind in {'GEOSITE', 'GEOIP'}:
                _, category = sync.geo_category(kind, name)
                url = f'{sync.FASTLY}/{sync.METACUBEX_REPO}@meta/geo/{kind.lower()}/classical/{category}.list'
                body = 'DOMAIN,example.org\n' if kind == 'GEOSITE' else 'IP-CIDR,192.0.2.0/24\n'
                sources[kind, category] = url, body
        rows, _, files = sync.render_rules(config, mapping, policies, report, geo_sources=sources)
        text = '\n'.join(rows)
        self.assertNotIn('GEOSITE,', text)
        self.assertNotIn('DOMAIN-REGEX,', text)
        self.assertTrue(all(x['rule'].startswith('PROCESS-NAME,') for x in report['skipped_rules']))
        self.assertEqual(rows[-1], 'FINAL,其他')

        def position(category, policy):
            return rows.index(f'RULE-SET,{sources["GEOSITE", category][0]},{policy}')

        google = position('google', 'Google')
        self.assertLess(position('youtube', '流媒体'), google)
        academic_path = sync.ROOT / 'rules/AcademicTools.yaml'
        academic_data = academic_path.read_bytes()
        tools = yaml.safe_load(academic_data)['payload']
        academic_url = f'{sync.FASTLY}/{sync.REPO}@main/shadowrocket-rules/local-AcademicTools.list'
        start = rows.index(f'RULE-SET,{academic_url},科研工具')
        self.assertEqual(files['local-AcademicTools.list'].splitlines(), tools)
        scholar = position('category-scholar-!cn', '学术资源')
        self.assertLess(google, start)
        self.assertLess(start, scholar)
        self.assertIn({
            'category': 'rule-set:academic-tools',
            'policy': '科研工具',
            'source_path': 'rules/AcademicTools.yaml',
            'source_rule_count': len(tools),
            'source_sha256': hashlib.sha256(academic_data).hexdigest(),
            'urls': [academic_url],
        }, report['rule_replacements'])
        self.assertLess(position('category-dev@cn', 'DIRECT'), position('category-dev', '软件开发'))
        self.assertLess(position('github-copilot', '软件开发'), position('github', '软件开发'))
        self.assertLess(position('category-games@cn', 'DIRECT'), position('category-games-!cn', '游戏平台'))
        self.assertLess(position('category-ai-!cn', '人工智能'), position('microsoft', 'Microsoft'))
        reject = f'RULE-SET,{sync.ANTI_AD_SHADOWROCKET_URL},REJECT'
        self.assertEqual(rows.count(reject), 1)
        self.assertLess(rows.index('DOMAIN,dig.bdurl.net,DIRECT'), rows.index(reject))
        self.assertIn(f'RULE-SET,{sources["GEOSITE", "cn"][0]},DIRECT', rows)
        self.assertTrue(all(row.startswith(f'RULE-SET,{sync.FASTLY}/')
                            for row in rows if row.startswith('RULE-SET,')))
        ip_rule_sets = [
            f"RULE-SET,{sources['GEOIP', name][0]},{policy},no-resolve"
            for name, policy in [('facebook', '通信社交'), ('twitter', '通信社交'),
                                 ('netflix', '流媒体'), ('google', 'Google')]
        ]
        self.assertEqual(rows[-6:], [
            *ip_rule_sets,
            f"RULE-SET,{sources['GEOIP', 'cn'][0]},DIRECT,no-resolve",
            'FINAL,其他',
        ])
        self.assertEqual([row for row in rows if row.startswith('IP-CIDR,')], [
            'IP-CIDR,1.1.1.1/32,软件开发,no-resolve',
            'IP-CIDR,8.8.8.8/32,Google,no-resolve',
        ])

    def test_domain_mrs_uses_category_from_url_and_fetches_once(self):
        config = {'rule-providers': {}, 'rules': ['RULE-SET,oc-cn-domain,DIRECT',
                  'RULE-SET,alias,PROXY', 'MATCH,DIRECT']}
        for name, mirror in [('oc-cn-domain', sync.FASTLY), ('alias', sync.CDN)]:
            config['rule-providers'][name] = {
                'type': 'http', 'behavior': 'domain', 'format': 'mrs',
                'url': f'{mirror}/{sync.METACUBEX_REPO}@meta/geo/geosite/cn.mrs'}
        url = f'{sync.FASTLY}/{sync.METACUBEX_REPO}@meta/geo/geosite/classical/cn.list'
        with patch.object(sync, 'fetch', return_value='DOMAIN,example.org\n') as fetch:
            sources = sync.load_geo_sources(config)
            fetch.assert_called_once_with(url)
        report = self.report()
        rows, _, _ = sync.render_rules(config, {}, {'DIRECT', 'PROXY'}, report, geo_sources=sources)
        self.assertEqual(rows, [f'RULE-SET,{url},DIRECT', f'RULE-SET,{url},PROXY', 'FINAL,DIRECT'])
        self.assertEqual(report['rule_replacements'][0]['provider'], 'oc-cn-domain')

    def test_unrecognized_mrs_fails_before_download(self):
        provider = {'type': 'http', 'behavior': 'domain', 'format': 'mrs'}
        config = {'rule-providers': {'cn': provider}, 'rules': ['RULE-SET,cn,DIRECT', 'MATCH,DIRECT']}
        for url in ('https://example.org/cn.mrs', f'{sync.FASTLY}/{sync.METACUBEX_REPO}@meta/geo/geosite/../cn.mrs'):
            provider['url'] = url
            with self.assertRaisesRegex(ValueError, 'Unmapped rule provider'):
                sync.load_geo_sources(config)

    def test_ip_ruleset_accepts_both_address_families(self):
        verified = sync.validate_native('IP-CIDR,192.0.2.0/24\nIP-CIDR,2001:db8::/32\n',
                                        'https://test.test/geoip.list', ip_only=True)
        self.assertEqual(verified['checked_rule_count'], 2)

    def test_ip_ruleset_rejects_non_cidr_rules(self):
        for source in ('', 'DOMAIN,example.org', 'IP-CIDR,192.0.2.0/99', 'IP-CIDR,192.0.2.1'):
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, 'rule'):
                sync.validate_native(source, 'https://test.test/geoip.list', ip_only=True)

    def test_local_provider_rejects_invalid_payloads(self):
        provider = {'type': 'http', 'behavior': 'classical', 'format': 'yaml',
                    'url': f'{sync.RAW}/{sync.DEFAULT_REPO}/main/rules/Test.yaml'}
        config = {'rules': ['RULE-SET,test,DIRECT', 'MATCH,DIRECT'], 'rule-providers': {'test': provider}}
        with TemporaryDirectory() as workdir:
            root = Path(workdir)
            path = root / 'rules/Test.yaml'
            path.parent.mkdir()
            for payload in ('- DOMAIN,example.org\n', 'payload: []\n', 'payload: [null]\n',
                            'payload:\n  - DOMAIN,example.org,DIRECT\n', 'payload:\n  - PROCESS-NAME,app.exe\n'):
                path.write_text(payload, encoding='utf-8')
                with self.subTest(payload=payload), self.assertRaisesRegex(ValueError, 'rules/Test.yaml:'):
                    sync.render_rules(config, {}, {'DIRECT'}, self.report(), root=root)

    def test_local_classical_text_provider_links_existing_file(self):
        path = 'rules/Personal.list'
        provider = {'type': 'http', 'behavior': 'classical', 'format': 'text',
                    'url': f'{sync.CDN}/{sync.REPO}@main/{path}'}
        config = {'rules': ['RULE-SET,personal,DIRECT', 'MATCH,DIRECT'],
                  'rule-providers': {'personal': provider}}
        with TemporaryDirectory() as workdir:
            root = Path(workdir)
            (root / 'rules').mkdir()
            (root / path).write_text('DOMAIN,example.org\n', encoding='utf-8')
            rows, checked, files = sync.render_rules(config, {}, {'DIRECT'}, self.report(), root=root)
        url = f'{sync.FASTLY}/{sync.REPO}@main/{path}'
        self.assertEqual(rows, [f'RULE-SET,{url},DIRECT', 'FINAL,DIRECT'])
        self.assertEqual(checked[url]['checked_rule_count'], 1)
        self.assertEqual(files, {})

    def test_unknown_or_nonlocal_provider_fails(self):
        config = {'rules': ['RULE-SET,test,DIRECT', 'MATCH,DIRECT']}
        with self.assertRaisesRegex(ValueError, 'Undefined rule provider: test'):
            sync.render_rules(config, {}, {'DIRECT'}, self.report())
        config['rule-providers'] = {'test': {'type': 'http', 'behavior': 'classical', 'format': 'yaml'}}
        for url in ('https://example.com/rules/Test.yaml',
                    f'{sync.RAW}/{sync.DEFAULT_REPO}/main/rules/../Test.yaml',
                    f'{sync.FASTLY}/other/repo@main/rules/Test.yaml',
                    f'{sync.FASTLY}/{sync.DEFAULT_REPO}@main/rules/../Test.yaml'):
            config['rule-providers']['test']['url'] = url
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, 'Unmapped rule provider: test'):
                sync.render_rules(config, {}, {'DIRECT'}, self.report())

    def test_composite_mapping_preserves_policy_and_order(self):
        config = {'rules': ['DOMAIN,first.test,DIRECT', 'GEOSITE,test,AI', 'MATCH,DIRECT']}
        mapping = {'test': {'urls': ['https://test.test/a.list', 'https://test.test/b.list'],
                            'rules': ['DOMAIN-SUFFIX,supplement.test']}}
        with patch.object(sync, 'fetch', side_effect=HTTPError('https://test.test/', 404, 'Not Found', {}, None)):
            sources = sync.load_geo_sources(config)
        rows, _, _ = sync.render_rules(config, mapping, {'DIRECT', 'AI'}, self.report(), geo_sources=sources)
        self.assertEqual(rows, ['DOMAIN,first.test,DIRECT', 'RULE-SET,https://test.test/a.list,AI',
            'RULE-SET,https://test.test/b.list,AI', 'DOMAIN-SUFFIX,supplement.test,AI', 'FINAL,DIRECT'])

    def test_official_same_name_takes_precedence_over_mapping(self):
        config = {'rules': ['GEOSITE,new@cn,DIRECT', 'MATCH,DIRECT']}
        mapping = {'new@cn': {'urls': ['https://test.test/fallback.list']}}
        url = f'{sync.FASTLY}/{sync.METACUBEX_REPO}@meta/geo/geosite/classical/new@cn.list'
        with patch.object(sync, 'fetch', side_effect={url: 'DOMAIN,example.org\n'}.__getitem__):
            sources = sync.load_geo_sources(config)
        report = self.report()
        rows, _, files = sync.render_rules(config, mapping, {'DIRECT'}, report, geo_sources=sources)
        self.assertEqual(rows, [f'RULE-SET,{url},DIRECT', 'FINAL,DIRECT'])
        self.assertEqual(files, {})
        self.assertEqual(report['rule_replacements'][0]['source_rule_count'], 1)

    def test_mixed_geosite_uses_second_cdn_when_fastly_is_blocked(self):
        config = {'rules': ['GEOSITE,new@cn,DIRECT', 'MATCH,REJECT']}
        url = f'{sync.CDN}/{sync.METACUBEX_REPO}@meta/geo/geosite/classical/new@cn.list'
        with patch.object(sync, 'fetch', side_effect=[
            HTTPError(url, 403, 'Package size exceeded', {}, None),
            'DOMAIN-SUFFIX,a.example.org\nDOMAIN-REGEX,^cdn\\.example\\.org$\n',
        ]):
            sources = sync.load_geo_sources(config)
        report = self.report()
        rows, _, files = sync.render_rules(config, {}, {'DIRECT', 'REJECT'}, report, geo_sources=sources)
        self.assertEqual(rows, [f'RULE-SET,{url},DIRECT', 'FINAL,REJECT'])
        self.assertEqual(files, {})
        self.assertEqual(report['rule_replacements'][0]['source_url'], url)
        self.assertEqual(report['rule_replacements'][0]['domain_regex_count'], 1)

    def test_origin_rules_are_mirrored_when_both_cdns_are_blocked(self):
        config = {'rules': ['GEOIP,CN,DIRECT,no-resolve', 'MATCH,REJECT']}
        body = 'IP-CIDR,192.0.2.0/24\nIP-CIDR,2001:db8::/32\n'
        error = HTTPError('https://test.test/', 403, 'Package size exceeded', {}, None)
        with patch.object(sync, 'fetch', side_effect=[error, error, body]) as fetch:
            sources = sync.load_geo_sources(config)
        origin = f'{sync.RAW}/{sync.METACUBEX_REPO}/meta/geo/geoip/classical/cn.list'
        self.assertEqual(fetch.call_args.args, (origin,))
        report = self.report()
        rows, checked, files = sync.render_rules(config, {}, {'DIRECT', 'REJECT'}, report, geo_sources=sources)
        url = f'{sync.FASTLY}/{sync.REPO}@main/shadowrocket-rules/geoip-cn.list'
        self.assertEqual(rows, [f'RULE-SET,{url},DIRECT,no-resolve', 'FINAL,REJECT'])
        self.assertEqual(files, {'geoip-cn.list': body})
        self.assertEqual(checked[url]['checked_rule_count'], 2)
        self.assertEqual(report['rule_replacements'][0]['source_url'], origin)

    def test_missing_or_unusable_geosite_leaves_generated_files_intact(self):
        with TemporaryDirectory() as workdir:
            root = Path(workdir)
            (root / 'scripts').mkdir()
            (root / 'scripts/shadowrocket-rule-map.json').write_text('{}')
            (root / 'Merge.yaml').write_text('proxy-groups: []\nrules: ["GEOSITE,new,DIRECT", "MATCH,DIRECT"]\n')
            targets = [root / name for name in ('Merge.json', 'Shadowrocket.conf', 'conversion-report.json')]
            for path in targets:
                path.write_text('previous version')
            for responses in ([HTTPError('https://test.test/new.list', 404, 'Not Found', {}, None)] * 3,
                              [r'DOMAIN-REGEX,^api\d+\.example\.org$']):
                with self.subTest(responses=responses), patch.object(sync, 'ROOT', root), patch.object(
                    sync, 'fetch', side_effect=responses,
                ), self.assertRaisesRegex(ValueError, '(GEOSITE |mapping for: )new'):
                    sync.build()
                self.assertTrue(all(path.read_text() == 'previous version' for path in targets))

    def test_unknown_rule_type_fails(self):
        with self.assertRaises(ValueError):
            sync.render_rules({'rules': ['NEW-TYPE,x,DIRECT', 'MATCH,DIRECT']}, {}, {'DIRECT'}, self.report())

    def test_html_and_empty_downloads_are_rejected(self):
        for data in ['', '<html>404 Not Found</html>', '# empty list']:
            with self.subTest(data=data), self.assertRaises(ValueError):
                sync.validate_native(data, 'https://test.test/a.list')

    def test_select_stays_manual(self):
        line = sync.group_line({'name': '固定', 'type': 'select', 'include-all': True}, [])
        self.assertTrue(line.startswith('固定 = select,'))
        self.assertNotIn('interval=', line)


if __name__ == '__main__':
    unittest.main()
