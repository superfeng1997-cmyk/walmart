# Harbor 1.10 · 美国站报表下载与广告导入

## 今天需要下载哪一份

若商品、订单、库存已由 Marketplace API 提供，先核对覆盖日期。只为补广告数据时，优先下载 Walmart Connect 的 **Item Performance**。需要按天算利润时，优先选择有 Date 列的 Daily 明细。文件没有日期列时按整段汇总查看。

进入「广告表现 → 导入广告报表」选择文件。全部来源在「数据中心 → 报表下载清单」，可导出 CSV。清单按美国站英文名和接口类型整理，菜单、权限及导出列可能随账户或版本变化。先核对来源，再看名称。

导入后可切到「AI 广告分析」。按日数据使用所选日期，整段文件使用下载时的原始范围。分析页不重复导入，也不把不同文件的花费相加。[查看分析口径](data.md#ai-广告分析)

## Walmart Connect · Ad Center

在广告后台查找 **Sponsored Search → Reports → On-demand Reports** 或对应的报表导出功能。请核对广告主、美国站、美元、时区、日期和归因窗口。下表的接口类型用于辅助识别，网页名称可能有差异。

| 英文名称 | 对应接口类型 | 在 Harbor 中的用途 |
|---|---|---|
| Item Performance | `adItem` | **首选**。推广商品日报，按 SKU 计入广告花费 |
| Item Keyword Performance | `itemKeyword` | 带推广商品和关键词的日报。与上一项按日二选一，不重复计费 |
| Campaign Performance | 活动层级导出 | 活动日报，仅独立分析 |
| Ad Group Performance | `adGroup` | 广告组日报，仅独立分析 |
| Keyword Performance | `keyword` | 关键词日报，仅独立分析 |

**不要混用** Seller Center 的经营报表 Item Performance Report 与广告后台的 Item Performance。Attributed Purchases 侧重实际购买的商品，不能用购买商品 ID 代替推广商品 ID。

### 没有 Date 列的原表

直接选择 `ItemPerformance_` 或 `ItemKeywordPerformance_` 开头的原始 CSV。在「核对广告报表范围」选择下载时设置的「全部时间」「自定义起止日期」或「日期待核实」。文件名中的生成时间不作为业务日期。归因天数以下载时的设置为准，无法确认时保留「未注明」。

先导入商品表可建立 Item Id 与 SKU Id 的广告商品对照。关键词表可按搜索词、投放词和匹配方式查看。即使没有本店商品目录，也可以先独立分析。整段汇总不改变逐日广告账目和利润，不能将全期金额直接拆成某日的花费。相同店铺、报表、已知统计范围及归因窗口再次上传时，预览提示是否替换该份汇总。日期待核实时按文件内容区分。

### 带 Date 列的日报

1. **文件**　支持 UTF-8 CSV、TSV、带编码标记的 UTF-16 表格、单个可见工作表的 XLSX，以及只含一份上述报表的 ZIP。单份最多 10 MB、50,000 行。不要上传加密文件、宏、公式、跨日合计、买家资料或密钥。保留长编号和前导零，避免在 Excel 中改成科学计数法。
2. **核心列**　保留 Date、Campaign ID 或 Campaign Name、Clicks、Ad Spend、Total Attributed Sales。美国日期如 `01/02/2026` 代表 1 月 2 日。系统按原表自然日入账，不自动换算时区。广告金额可含美元符号或千位分隔符。未知的货币、空金额和总计行请先核实。
3. **商品列**　计入利润时还要有 Seller SKU 或推广商品 Item ID。优先匹配本店已导入的 SKU。只含 Item ID 时，可以在「数据中心 → 商品目录」上传 Item Report。已有目录可选「只建立 Item ID 与已有 SKU 的对应关系」。单次有 30 个以内未匹配 ID 时也可逐个指定 SKU，确认后保留对应关系。
4. **归因**　同时出现 7、14、30 天等列时，只选择一列总归因销售额。不要把不同窗口相加，也不要用直接归因、间接归因、订单数、ROAS 等列代替。列名没有写明窗口时，核对下载设置后再确认。
5. **预览**　核对店铺、日期、SKU 数、点击、花费及归因销售额。确认前只在本机预览。核对失败时可以关闭重选。超过 5 分钟或其间有其他人更新店铺，请重新预览。
6. **核对完整性**　确认本店该日所有商品广告均已录入后，在「数据中心 → 广告数据完整性 → 核对日期」确认。无投放的日期也要核实。广告表现页可提前查看本次金额，简报的广告指标和预估利润需等日期覆盖完整，利润还依赖历史成本。

没有 SKU 的活动、广告组、关键词日报选「独立分析」。可以在「广告表现」切换对应报表和归因窗口查看、筛选、导出。这些数据不会更新商品利润、商品广告总额或日期完整性。

### 重复上传和更正

同店、同日、同一推广 SKU、活动及分组的记录按键更新。重复上传同一份原表不会叠加花费。同一天的商品广告要沿用相同报表、归因窗口和分组列。建议固定使用 Campaign ID 和 Ad Group ID。旧版七列模板已入账的日期，请继续使用原模板。更正金额或新增记录后，变化日期需重新确认完整性。

**文件未包含的旧记录会保留。** 不要把两个包含相同日期和商品的切片当成可直接相加的批次。若更换分组、改活动名称或需要删除错误历史记录，先备份并核对原始数据。商品归因销售额用于评估投放，不与商品销售额相加。

## Seller Center 与自有资料

| 来源 | 用途 | 下载名称或资料 | 导入方式 |
|---|---|---|---|
| Seller Center | 商品与父子体 | Item Report · `ITEM` | 原表可导入。建目录需 SKU、Product Name、Price、Published Status。Item ID 可用于广告匹配，Variant Group ID 可用于分组。自定义归属另用父子体模板 |
| WFS | 库存 | WFS Inventory Health Report | 需整理。提取可售数量，补在途、预计可售日及快照日。可售量也可从 API 获取 |
| WFS | 订单 | WFS Orders Report · `WFS_ORDERS` | 需整理。已用 API 的日期先查漏。手工导入时保留采购单号和行号等必要字段，移除买家资料 |
| WFS | 退货与退款 | WFS Customer Returns Report · `WFS_CUSTOMER_RETURNS` | 需整理。结合结算核对净损失和冲回，不能直接以退货数量估算 |
| Payments | 净回款 | Recon Report / Reconciliation Report | 需整理。按销售归属日和 SKU 汇总，核对费用及广告扣款 |
| WFS | 费用复核 | WFS Settlement Report · `SETTLEMENT` | 仅供核对。避免与 Recon Report 重复扣费 |
| Payments | 打款复核 | Payment Statement Report | 仅供核对。付款周期总额不能当作单个 SKU 的净回款 |
| Seller Center | 购物车 | Buy Box Report · `BUYBOX` | 仅供核对。对标商品及到手价请另行记录 |
| 自有资料 | 成本、竞品 | 采购与物流成本台账、竞品观察记录 | 使用工作台模板自行维护。采购、运费、关税等需使用自己的真实成本 |

## 广告 API 获批后

在本地版以管理员身份选择真实店铺，进入「广告表现 → 广告 API 设置」或「API 与 AI → Walmart Connect · 广告 API」。若获批资料为 Sponsored Search 合作伙伴签名方式，填写 Advertiser ID、Consumer ID、Key Version、Auth Token，选择配对的未加密 RSA 私钥 PEM。测试仅读取最新可用报表日期，另点「核验广告主」检查广告活动读取权限。不会自动拉取广告绩效或更改投放。若平台提供其他认证方式，请先继续导入文件。私钥和令牌不要发送到聊天、截图或仓库。

## 适用范围与参考入口

Item Performance 和 Item Keyword Performance 两种无日期列的 CSV 已用实际导出格式核对。广告 API 只使用本机生成的签名密钥和模拟响应测试，未连接真实广告账号。其他英文名称参照美国站常用写法和公开的 [OpenAPI 规范镜像](https://pypi.org/project/mcp-walmart-ads/0.5.1/)，未在 Walmart 帮助中心逐项核实。请以该账号当前页面、实际列名和平台文档为准。

- [Walmart Connect 开发者入口](https://developer.walmart.com/advertising-partners)
- [Sponsored Search 报表字段参考](https://developer.walmart.com/advertising-partners-search/docs/parameters-generated-by-snapshot-reports-v2-updated)
- [美国站 Marketplace API](https://developer.walmart.com/us-marketplace)
- [Walmart Marketplace Learn](https://marketplacelearn.walmart.com/)
- [Walmart Connect 帮助中心](https://advertisinghelp.walmart.com/)
