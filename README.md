# clash-config

Clash Verge Rev 的 Merge（全局扩展）配置文件备份。

## Merge.yaml 变更记录

### 2026-12-20

- 37 个 GEOSITE 分类改用 MetaCubeX 域名 MRS，保留原有策略和顺序。大陆域名集名为 `oc-cn-domain`，与 OpenClash 自动添加的名称一致。OpenClash 开启大陆绕过时选择 MetaCubeX cn.mrs，运行配置可能覆盖源文件中的 URL 和更新周期。
- Shadowrocket 根据官方 MRS 地址中的文件名查找同类 classical 文本列表，复用下载与校验逻辑。同一分类只下载一次。MRS 与文本列表的正则和关键词覆盖可能不同，未追加补充规则。

### 2026-11-04

- **策略组名称去除 emoji**：各策略组已配置 `icon`，名称中的 emoji 与图标重复，故全部移除（如 `📖 学术资源` → `学术资源`、`Ⓜ️ Microsoft` → `Microsoft`）。
  `rules`、各组的 `proxies`、`default-selected` 中的引用同步改名。
- **地区组 `filter` 保留 emoji**：`香港` / `台湾` / `日本` / `新加坡` / `美国` 的过滤正则中的国旗（如 `🇭🇰`）用于匹配订阅节点名称，不属于策略组名称，未改动。
- **图标调整**：`学术资源` 改用出版社图标（Elsevier），`科研工具` 改用维基百科图标。

### 2026-11-03

| 项 | 旧值 | 新值 |
| --- | --- | --- |
| `dns.fake-ip-range6` | `fdfe:dcba:9876::1/64` | `2001:2::0/64` |
| `proxy-groups` 共用模板 `&auto.interval` | `1800` | `3600` |

- **`dns.fake-ip-range6`**：IPv6 fake-ip 网段改为 `2001:2::/64`。
- **`proxy-groups` 中 `&auto` 锚点的 `interval`**：`url-test` 健康检查间隔 30min → 60min。
  影响 🇭🇰 香港 / 🇨🇳 台湾 / 🇯🇵 日本 / 🇸🇬 新加坡 / 🇺🇸 美国 / ⚡ 自动选择 共 6 个组；
  `故障转移`（fallback，`interval: 600`）不受影响。
- 其余内容（`rules`、`nameserver-policy`、各业务策略组、`exclude-filter`）未改动。

> 本地文件由 Clash Verge Rev 以 CRLF 保存，仓库内统一为 LF。

## 自动同步

唯一日常配置源是 `Merge.yaml`。提交到 `main` 后，GitHub Actions 自动生成并提交 `Merge.json`、`Shadowrocket.conf`、`conversion-report.json` 和小火箭引用的文本规则集。JSON 是原 Clash YAML 的完整解析结果。

GeoSite 和 GeoIP 优先使用 MetaCubeX 官方同名 classical 列表，包括 `cn`。下载地址优先用 `fastly.jsdelivr.net`，其次用 `cdn.jsdelivr.net`。两处均无法提供的官方文件会原样镜像到本仓库。官方确实没有同名列表时，脚本查找本地映射，两处均缺失时会报错。官方列表里的 `DOMAIN-REGEX` 条目会记入转换报告，小火箭对这些条目的支持尚未实测。

### 使用与更新

1. 将包内文件按原目录结构上传到仓库，尤其 `.github/workflows/yaml-to-json.yml`。
2. 在 Actions 中查看 `Sync client configurations`，也可用 `Run workflow` 手动运行。
3. 在小火箭单独导入节点订阅，再下载并启用下面的远程配置，使用配置模式：

`https://fastly.jsdelivr.net/gh/tripper-kevin/clash-config@main/Shadowrocket.conf`

GitHub 更新配置后，手机需更新远程配置。生成时检查规则来源、内容和格式，并在报告中记录条数与摘要。本仓库生成的文本列表随配置一同发布。

### 分流安排

- 保留原配置的业务分组与规则顺序；国内游戏资源仍先直连，随后匹配游戏平台。
- IP 分流位于域名规则之后。Facebook、X 和 Telegram 走“通信社交”，Netflix 走“流媒体”，Google 走“Google”。业务 IP 规则之后还有中国 IP 直连及“其他”兜底。
- 同一规则和同一出口的重复项自动合并。

### 维护入口

`scripts/shadowrocket-rule-map.json` 的每项包含：

- `urls`：直接引用的远程 RULE-SET，可写多个。
- `rules`：补充的域名规则，不附出口；生成时沿用 YAML 对应策略。
- `ip_only`：表示 `urls` 指向纯 IP 网段列表。生成时校验 IPv4 和 IPv6 网段，并把 YAML 中的 `no-resolve` 参数保留在小火箭的 `RULE-SET` 引用上。
- `note`：用途说明。

普通类别键对应 GEOSITE 名称，带 `geoip:` 前缀的键对应 GEOIP 名称，国家代码用小写。映射只在官方没有同名列表时生效。

`bdurl.net` 及其子域名在 anti-AD 之前放行并直连。Mihomo 使用国内 DNS 解析这些域名。小火箭沿用直连 DNS，广告拦截使用 anti-AD 官方文本列表。对于本仓库 `rules/` 下的自建 `classical` provider，`format: text` 的 `.list` 或 `.txt` 文件可直接引用。YAML 则自动转换到 `shadowrocket-rules/`，主配置引用生成文件的 Fastly 链接。

### 平台处理

Windows 的 `PROCESS-NAME` 不写入 iPhone 配置，这是当前唯一按平台省略的规则类型。

### DNS 与客户端差异

- Mihomo 用阿里和腾讯的明文 DNS 引导解析并解析命中 `oc-cn-domain` 的域名。校园网、网络认证等指定域名优先使用系统解析。直连出口遵循 `nameserver-policy`，未命中策略时使用国内 DoH。代理节点也使用国内 DoH。未命中策略的普通查询使用海外 DoH，依靠路由规则选择出口。DNS 监听地址由客户端配置，路由器使用 DNS 转发时要确认监听端口。
- Android 在模板显式启用 DNS 时整段替换订阅中的 DNS，避免继承旧监听地址、回退服务器和解析策略。其余对象仍递归合并。
- Shadowrocket 的 `direct-dns-server` 和 `proxy-dns-server` 均使用国内 DoH。转换脚本未将 `oc-cn-domain` 的明文 DNS 策略导出到小火箭，该集合内的直连域名也可能使用国内 DoH。当前模板下，两个海外 DoH 地址都使用 `#proxy` 经默认节点查询。小火箭单独将最后一个海外 DoH 设为备用，以免空值回退到系统 DNS。备用请求的代理行为需在设备上验证。
- `private` 的普通域名和后缀由同一份 classical 列表展开到 `always-real-ip` 和 `[Host]`。单标签正则和独立的 `*` 跳过，避免匹配全部域名。国内直连依赖路由与直连 DNS，真实 IP 例外只近似保留 `*.cn`、`qq.com`、`*.qq.com`。校园网、网络认证和自有域名保留系统解析。

转换报告的 `conversion_summary` 按客户端手动设置、近似转换和未验证项分类。`dns_not_translated`、`unmapped_top_level` 和 `group_differences` 分别列出未映射的 DNS、顶层和策略组选项。广告规则仍通过 `REJECT` 拦截，无法保证 DNS 返回 NXDOMAIN。订阅更新地址由仓库路径生成，规则集缓存和更新周期由客户端管理。

`hosts` 转换：将指向 `0.0.0.0`/`::` 的完整域名和 `+.` 后缀域名转换成 `[Rule]` 开头的 `DOMAIN`/`DOMAIN-SUFFIX,...,REJECT`，优先于原分流规则；单个固定 IPv4/IPv6 地址转换成 `[Host]`，并开启 `use-local-host-item-for-proxy`。域名别名（如 Google Play 的 `services.googleapis.cn`）、多地址及无法确认语义的通配符映射不会猜测或固定解析 IP，而是逐项写入 `conversion-report.json` 的 `skipped_hosts`；成功项记录在 `host_conversions`。原 YAML/JSON 保留全部 hosts。若后缀拒绝与更具体的非拒绝 hosts 重叠，脚本报错以免误封。

策略组保留 select/url-test/fallback 与名称筛选，超时从毫秒转为秒。节点需在小火箭单独导入。

脚本做了自动校验和转换测试，未做小火箭真机测试。固定节点需要在手动分组选择具体节点，并留意客户端“测试并选择最快服务器”选项。

### 工作流与本地运行

工作流需要仓库 contents: write 权限，使用 GitHub 自动令牌，无需个人访问令牌。分支保护若禁止机器人提交，则需改用 PR。推送冲突会从最新 main 重新生成后重试，避免把旧 YAML 的产物推到新版本上。

```sh
python -m pip install PyYAML==6.0.2
python -m unittest discover -s tests -v
python scripts/sync_configs.py
```


### 规则来源

- [blackmatrix7/ios_rule_script 的 Shadowrocket 分类](https://github.com/blackmatrix7/ios_rule_script/tree/master/rule/Shadowrocket)
- [MetaCubeX 的 GeoSite 和 GeoIP 列表](https://github.com/MetaCubeX/meta-rules-dat/tree/meta/geo)
- [anti-AD 的 Surge 文本规则](https://fastly.jsdelivr.net/gh/privacy-protection-tools/anti-AD@master/anti-ad-surge.txt)
