# DSH_MCP_for_windows

面向 Windows 的自托管 DeepSeek Harness（DSH）集成项目，将 DSH Web 界面、ACP Agent 运行时、ContextForge MCP 网关和 Desktop Commander 整合为一套可本地部署、可远程调用的服务。

**同一套 DSH 运行时，两种操作入口：** 既可以在浏览器中与 Agent 交互，也可以通过 MCP 客户端远程创建、控制和继续 Agent 会话。

> 当前状态：预发布。以下部署说明基于已完成本地验收的源码，源码正在准备公开发布。

## 主要功能

- **Web 与 ACP 会话共享：** 通过 MCP 创建 Agent 会话，在 DSH Web 中查看其工作过程，并继续同一会话。
- **异步 Agent 控制：** 提交长时间运行的任务、查询进度、列出及恢复会话、补充指令、取消请求，以及处理权限请求。
- **按模型供应商设置 SOCKS5：** 针对不同 Provider 独立配置代理，支持模型发现及推理请求，其他 Provider 可以保持直连。
- **统一 MCP 网关：** 通过 ContextForge 将 DSH 和 Desktop Commander 注册为独立的虚拟 MCP Server，统一管理工具发现、认证和授权。
- **Windows 本地操作：** 通过 Desktop Commander 调用文件、终端及进程管理工具，支持配置工作区边界，并限制部分可修改服务配置的工具。
- **可选 mTLS 双向认证：** 通过 Caddy 验证客户端证书及其身份，限制允许访问的 MCP 路径，并支持注入对应虚拟服务器的访问令牌。

## 系统架构

```text
本地浏览器                    MCP 客户端
    |                             |
    |                       可选 Caddy / mTLS
    |                             |
    |                      ContextForge 网关
    |                             |
    |                   +---------+---------+
    |                   |                   |
    |             ACP-to-MCP 适配层    Commander MCP 桥接
    |                   |                   |
    +-----------> DSH Web / ACP        Desktop Commander
                        |
                  本地工具及会话
                        |
               模型 Provider（可选 SOCKS5）
```

ContextForge 直接使用上游软件包，无需维护其独立分支。项目的主要集成工作集中于 ACP-to-MCP 协议适配、DSH 持久化运行进程、异步任务管理、Commander 桥接，以及 Windows 下的依赖安装和服务编排。

| 组件 | 职责 | 默认本地端口 |
| --- | --- | --- |
| DSH Web / ACP | Agent 运行时及 Web 界面 | `3081` |
| ContextForge | MCP 网关及管理界面 | `4444` |
| 本地后端 | DSH ACP 适配与 Commander MCP 桥接 | `4445` |
| Caddy | 可选的证书认证入口 | 自行配置 |

内置服务默认监听 loopback 地址。本地部署无需开放公网监听端口。

## 上游组件

| 组件 | 已验收版本 |
| --- | --- |
| DeepSeek Harness | `0.2.2-rc.5` |
| ContextForge（`mcp-contextforge-gateway`） | `1.1.3` |
| Desktop Commander | `0.3.6` |
| Caddy（可选，独立测试） | `2.11.9` |

项目针对固定版本的 DSH 源码应用少量可审查的补丁，实现 Web/ACP 会话共享及按 Provider 配置 SOCKS5。各上游依赖保留原有许可证。

## 部署方式

### 1. 环境要求

- Windows 10 或 11
- Python 3.12 或更新版本（Python 3.14 已测试）
- Node.js 24.9 或更新版本、npm、Corepack 和 Git
- 安装过程中能够访问对应软件包仓库及上游源码

### 2. 安装与启动

源码发布后，克隆仓库，在项目根目录执行：

```powershell
py -3 install.py
.\.venv\Scripts\python.exe local_stack.py --no-open
```

安装程序获取指定版本的 DSH，应用补丁并构建，安装所需的 Python 和 Node.js 依赖，并建立独立的运行环境、工作区及配置。

启动程序负责启动网关、MCP 后端及 DSH Web/ACP 服务。根据生成的本地配置及启动日志进行检查，如遇端口冲突可自行调整。

在本地 DSH 环境中配置自己的模型供应商及 API 密钥。项目不包含真实 API 密钥、用户对话记录和生产环境凭据。

### 3. 连接 MCP 客户端

使用 ContextForge 中注册的 DSH 或 Desktop Commander 虚拟 MCP Server 地址及对应访问令牌。建议分别配置各服务的访问权限，避免向 MCP 客户端开放网关管理员权限。

### 4. 可选：使用 mTLS 提供远程访问

建议首先完成本地部署与验收。

如需远程访问，可参考 `Caddyfile.template` 及 mTLS 相关文档，配置自己的服务端证书、客户端 CA、允许的客户端证书身份、访问路径和对应服务的令牌，并自行建立网络入口。

已验收的本地 mTLS 配置具有以下行为：

- 持有效客户端证书的客户端可访问对应 MCP 服务。
- 无客户端证书，即使具有有效 Bearer Token，也无法通过认证。
- Caddy TLS 入口拒绝明文 HTTP。
- 网关、后端及 Web 服务保持 loopback 监听，避免通过其他网络接口直接绕过认证。

远程部署时，请勿直接暴露上述内部端口，也不要配置绕过证书认证的备用访问入口。

Tailscale、Funnel、公共 DNS、证书生命周期及其他隧道服务不属于安装程序的管理范围，请根据实际网络环境自行配置。

## 推荐使用 Agent 进行生产环境适配

**本项目在设计阶段有意保留了大量便于 Agent 阅读、理解和修改的配置文件、启动入口、协议适配层及部署模板。**

建议直接将自己的预期生产环境作为上下文，交给具备代码修改能力的 Agent：

1. 检查本机环境、现有服务、依赖版本、目录结构及端口占用。
2. 根据实际使用场景调整模型 Provider、代理配置、工作区及服务编排。
3. 根据自身网络结构和安全要求配置 MCP 访问权限、证书及远程入口。
4. 在独立工作区进行安装和验收，确认功能及认证行为后再迁入生产环境。

建议保留上游协议本身的约束，并将环境专属的修改集中在配置和适配层。真实密钥、证书私钥、运行配置及对话数据应保持在 Git 仓库之外。

## 验收情况与当前限制

- 已完成独立环境安装、构建、Web/ACP 会话共享及模拟模型服务的 SOCKS5 路由测试。
- 验收环境中 ContextForge 提供 17 个 DSH ACP 工具及 24 个 Desktop Commander 工具。
- 本地严格 mTLS 模式与 loopback HTTP 模式均返回完整 DSH 工具列表；Caddy 入口拒绝明文 HTTP 和无证书 TLS 请求，内部服务无法通过非 loopback 网络接口直接访问。
- 曾观察到 ACP 偶发初始化超时。测试环境正常初始化约需 9 秒，原偶发问题的具体触发条件尚未确定。
- 公网入口及真实外部模型供应商的凭据配置不在本次发布验收范围内。

## 开源许可证

本项目自行维护的集成代码计划采用 MIT 许可证。第三方组件仍遵循各自的原始许可证及署名要求。源码发布后请参阅 `LICENSE`、`LICENSES/` 以及 `THIRD_PARTY_NOTICES.md`。

