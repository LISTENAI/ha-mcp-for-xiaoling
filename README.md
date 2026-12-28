# 小聆 MCP for Home Assistant

通过小聆 AI 控制 Home Assistant 中的灯、开关、空调和其他设备。

## 从 0.x 升级到 1.0.0

1.0.0 首次接入小聆 AI 生产环境。0.x 使用测试环境，升级前请备份 Home Assistant。升级后原有设备保留在本地，需使用正式版小程序逐台重新配对。

1. 更新插件并重启 Home Assistant，保留原有集成。
2. 在正式版小程序中选择原设备，进入「设置 → 第三方服务绑定 → 个人 MCP 服务绑定」获取新配对码。
3. 在 HA 的小聆 MCP 集成页点击「添加设备」，输入新配对码并选择 Device control。配对成功后，新凭据会替换同一设备的测试凭据。
4. 回到小程序确认服务状态和开关，再尝试查询设备状态。

## 使用前提

- 已安装并正常运行 Home Assistant
- Home Assistant 2026.11 及以上版本使用内置的 Marketplace；更低版本需要先安装 HACS

## 安装与绑定

### 1. 获取配对码

打开 **小聆 AI 小程序**，进入：

**设置 → 第三方服务绑定 → 个人 MCP 服务绑定**

复制页面中的配对码。配对码有效时间较短，请在获取后尽快完成绑定。

### 2. 安装插件

1. 打开 Home Assistant，进入 **设置 → Marketplace**。
2. 搜索 `xiaoling` 或 `ha-mcp-for-xiaoling`。
3. 找到 **MCP Server for xiaoling**，点击安装。
4. 安装完成后重启 Home Assistant。

Home Assistant 2026.11 以下版本，请在 HACS 中操作。

如果搜索不到插件，请先手动添加自定义仓库：

1. 打开 Marketplace，点击右上角 **从链接添加**。
2. 输入仓库地址：`https://github.com/LISTENAI/ha-mcp-for-xiaoling`。
3. 点击 **添加**，按提示连接 GitHub。
4. 返回 Marketplace，搜索 `xiaoling` 或 `ha-mcp-for-xiaoling`，然后安装插件。

### 3. 添加设备

在 **MCP Server for xiaoling** 插件中点击 **添加设备**，输入小聆 AI 小程序中的配对码并提交。

配对成功后，小聆 AI 即可通过 MCP 控制 Home Assistant 中已公开的设备。

如果提示配对码无效或已过期，请回到小聆 AI 小程序重新生成配对码后再试。
