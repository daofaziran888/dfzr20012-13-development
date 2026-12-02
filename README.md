# 合同风险条款审查台

法务、业务人员和签约方在审查台中对合同条款进行文本比对、风险提示和条款修正，系统基于本地规则匹配识别常见条款陷阱并提供替换建议。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/diff_view.py 条文差异处置视图专用接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/clause_diff.py 条文解析/匹配/语义差异引擎
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 合同登记 | `contract` | 合同 | 合同名称、签约主体、合同金额 |
| 条款扫描 | `clause_scanner` | 扫描报告 | 被扫合同、扫描范围、扫描结果 |
| 风险记录 | `risk_entry` | 风险条目 | 风险类型、涉及条款、严重程度 |
| 修正建议 | `replacement` | 建议条目 | 原文摘录、风险说明、修正方案 |
| 审查规则 | `rule_set` | 规则 | 规则名称、适用情形、触发条件 |
| 模板管理 | `template` | 模板 | 模板名称、合同类型、版本号 |
| 版本比对 | `compare` | 比对记录 | 基准版本、对比版本、差异数量 |
| 审批流程 | `approval` | 审批节点 | 审批人、审批意见、审批时间 |
| 签章管理 | `stamp` | 签章记录 | 签章类型、用章时间、用章人员 |
| 签约方信息 | `party_info` | 签约方 | 主体名称、统一代码、法定代表人 |
| 归档记录 | `archive` | 归档 | 归档分类、保存位置、保管期限 |
| 到期提醒 | `expiry` | 提醒记录 | 关联合同、到期性质、提醒日期 |
| 条款冲突 | `conflict` | 冲突记录 | 冲突条款、冲突根源、协商方案 |
| 补充协议 | `amendment` | 补充协议 | 原始合同、补充内容、签署日期 |
| 争议案件 | `dispute` | 案件 | 案由、涉案合同、标的金额 |
| 风险统计 | `statistics` | 统计报告 | 统计周期、合同总数、风险合同数 |
| 外聘意见 | `external_opinion` | 意见书 | 律所名称、出具日期、法律意见 |
| 案例库 | `knowledge` | 案例 | 案例名称、案由分类、裁判结果 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 条文差异处置视图

版本比对在字段差异之外，另提供按合同原文核对的条文差异处置视图（前端路由
`/compare/clause-diff`，导航「条文差异处置」）。

接口前缀 `/api/compare/clause-diff`：

| 接口 | 说明 |
| --- | --- |
| `POST /views` | 以两份确定合同的`合同条款文本`生成/刷新视图 |
| `GET /views` / `GET /views/{id}` | 列出或读取视图 |
| `GET /views/{id}/evidence/{新条号}` | 从新条号定位旧证据（条文移动回溯） |
| `POST /views/{id}/reviews` | 把一项未解决差异关联原文与外聘意见送审 |
| `POST /external-opinions/confirm` | 确认尚待确认的外聘意见 |

处置规则：

- 差异只按两份确定的合同原文核对。条号变化但正文未改判为「条文移动」，
  不新增处置项，但保留新条号→旧条号/旧原文的定位关系。
- 正文变化（如单方解约改为双向解除）才进入语义复核清单，逐项列复核要点。
- 送审审批单携带视图所用两份原文、新旧条文与关联外聘意见；外聘意见记录实际
  适用范围，只能作为旧版原文证据，不能冒充新版条文。尚待确认或依据冲突的
  意见会被标注，审批可「不予受理」。
- 同一差异补证后可再次送审；已审批通过的差异不会随重新生成的清单再次送审。
- 审批通过才生成签章记录，用章修订范围仅包含真实批准的差异；不予受理不产生用章。
