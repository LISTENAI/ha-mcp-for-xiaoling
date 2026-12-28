# 本地开发与验证

在 Linux 或 Windows 的 WSL2 终端中进入仓库根目录。以下命令使用独立的虚拟环境和 HA 测试配置目录。

## 运行单元测试

使用 Python 3.14 和 uv 安装项目指定的依赖。

```bash
uv venv --python 3.14
uv pip install -r requirements_test.txt
.venv/bin/python -m unittest discover -s tests -p 'test_*.py'
```

## 准备独立的测试实例

创建测试目录，并将小聆 MCP 集成链接到该目录。已有配置会保留。

```bash
mkdir -p dev/ha-config/custom_components
ln -s "$PWD/custom_components/xiaoling_mcp" dev/ha-config/custom_components/xiaoling_mcp
```

首次使用时，创建 `dev/ha-config/configuration.yaml` 并写入以下内容。

```yaml
default_config:
logger:
  default: info
  logs:
    custom_components.xiaoling_mcp: debug
```

## 使用模拟服务

在独立的测试副本中，临时将 `custom_components/xiaoling_mcp/const.py` 里的 `XIAOLING_API_BASE` 设为 `http://127.0.0.1:8124`。模拟服务使用固定测试凭据，请在隔离环境中运行。测试结束后恢复仓库中的默认地址，发布前检查该文件的差异。

打开两个终端，在仓库根目录分别执行以下命令。

```bash
.venv/bin/python dev/mock_xiaoling_api.py
```

```bash
.venv/bin/hass -c dev/ha-config
```

1. 打开 [本地 HA 集成页面](http://localhost:8123/config/integrations)，完成初始化后添加小聆 MCP 集成。
2. 选择“添加设备”，使用测试配对码 `ABC123` 添加客厅设备，使用 `XYZ789` 添加卧室设备。
3. 访问 [模拟连接列表](http://127.0.0.1:8124/debug/connections)，确认两台设备各自建立连接。
4. 依次验证改名、禁用、重新启用和删除设备。操作某一台设备时，检查另一台设备是否仍可连接。

调试时查看两个终端的输出。测试结束后在各自终端按 Ctrl+C 停止进程。提交改动前确认测试配置、凭据和日志均留在本地。
