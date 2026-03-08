# VLM 评测系统

VLM (Vision Language Model) 评测系统是一个全链路自动化评测工具，支持批量评测 VLM 模型在视觉场景下的推理效果。

## 系统架构

### 方案一：后端部署在 Ubuntu (需要 SSH 隧道)

```
┌─────────────────┐      SSH隧道       ┌─────────────────┐      SSH       ┌─────────────────┐
│  Windows 客户端  │ ──────────────────>│  Ubuntu 服务器   │ ──────────────>│   域控 (IPD)    │
│  (前端 + 隧道)   │     localhost:5000 │  (后端 API)      │   172.31.x.x   │  (推理执行)     │
└─────────────────┘                     └─────────────────┘                 └─────────────────┘
```

### 方案二：后端部署在 Windows (无需 SSH 隧道，推荐)

```
┌─────────────────┐      HTTP直连      ┌─────────────────┐      SSH       ┌─────────────────┐
│  Windows 客户端  │ ──────────────────>│  Windows 服务器  │ ──────────────>│   域控 (IPD)    │
│  (前端)         │   <后端IP>:5000    │  (后端 API)      │   172.31.x.x   │  (推理执行)     │
└─────────────────┘                     └─────────────────┘                 └─────────────────┘

或者前后端同机：

┌──────────────────────────────────┐      SSH       ┌─────────────────┐
│         Windows 本机             │ ──────────────>│   域控 (IPD)    │
│  (前端 + 后端 API)               │   172.31.x.x   │  (推理执行)     │
│  localhost:5000 / localhost:8080 │                └─────────────────┘
└──────────────────────────────────┘
```

### 组件说明

| 组件 | 位置 | 功能 |
|------|------|------|
| 前端 Dashboard | Windows 客户端 | Web 界面，任务管理 |
| SSH 隧道 | Windows 客户端 | 转发 API 请求到后端 (仅 Ubuntu 后端需要) |
| 后端 API | Ubuntu/Windows 服务器 | 任务调度、数据处理 |
| 推理引擎 | 域控 (IPD) | VLM 模型推理执行 |

---

## 目录结构

```
vlm_eval/
├── api_server.py          # 后端 API 服务入口
├── api_batch.py           # 批量任务调度
├── api_input.py           # 输入处理
├── api_output.py          # 输出处理
├── api_rosbag.py          # ROS Bag 处理
├── api_storage.py         # 存储管理
├── start_tunnel.py        # SSH 隧道脚本 (仅 Ubuntu 后端需要)
├── quick_deploy.py        # 快速部署脚本
├── daily_cleanup.py       # 定时清理脚本
├── config/
│   └── pipeline_config.yaml  # 管道配置
├── modules/
│   ├── ssh_executor.py    # SSH 执行器
│   ├── postprocessor.py   # 后处理模块
│   ├── batch_queue.py     # 批量队列管理
│   └── storage_calculator.py # 存储计算
├── vlm_eval_dashboard/    # 前端文件
│   ├── index.html
│   ├── js/
│   │   ├── config.js      # 前端配置
│   │   ├── api.js         # API 调用
│   │   ├── app.js         # 主应用
│   │   └── batch_scheduler.js # 批量调度
│   └── css/
│       └── style.css
└── prompts/               # 提示词模板
    ├── xl/
    └── lrb/
```

---

## 后端部署 (Ubuntu 服务器)

### 1. 环境要求

- Ubuntu 18.04+ 或其他 Linux 发行版
- Python 3.8+
- 能够 SSH 访问域控 (IPD)

### 2. 安装依赖

```bash
# 创建项目目录
mkdir -p /home/<user>/vlm_eval
cd /home/<user>/vlm_eval

# 复制项目文件到服务器
# 可以使用 scp 或其他方式

# 安装 Python 依赖
pip3 install flask flask-cors pyyaml paramiko openpyxl pandas
```

### 3. 配置文件

编辑 `config/pipeline_config.yaml`:

```yaml
# SSH 连接配置 (连接域控)
ssh:
  host: "172.31.251.38"      # 域控 IP 地址
  port: 22
  username: "root"
  password: "your_password"
  timeout: 30

# 远程路径配置 (域控上的路径)
remote:
  data_root: "/opt/update/vlm_bag"    # 数据存放目录
  vlm_eval_script: "/opt/update/vlm_eval.py"  # 推理脚本路径

# 本地路径配置 (Ubuntu 服务器上的路径)
local:
  results_dir: "/home/<user>/vlm_eval/results"
  configs_dir: "/home/<user>/vlm_eval/configs"
  batch_queues_dir: "/home/<user>/vlm_eval/batch_queues"

# Bag 数据源配置
bag_source:
  type: "smb"                # smb 或 local
  host: "//192.168.x.x/share"
  username: "user"
  password: "password"
  mount_point: "/mnt/bag_data"
```

### 4. 启动后端服务

```bash
cd /home/<user>/vlm_eval

# 方式1: 直接启动
python3 api_server.py

# 方式2: 后台运行
nohup python3 api_server.py > /tmp/vlm_api.log 2>&1 &

# 方式3: 使用 systemd 服务 (推荐生产环境)
# 创建 /etc/systemd/system/vlm-api.service
```

### 5. 验证服务

```bash
curl http://localhost:5000/api/v1/health
# 应返回: {"status":"ok","version":"1.0.0"}
```

### 6. 设置定时清理 (可选)

```bash
# 添加 cron 任务，每天早上 9 点清理前一天的数据
crontab -e

# 添加以下行:
0 9 * * * cd /home/<user>/vlm_eval && python3 daily_cleanup.py >> logs/cron.log 2>&1
```

---

## 后端部署 (Windows 服务器) - 推荐

Windows 后端部署更简单，无需 SSH 隧道，前端可直接访问后端 API。

### 1. 环境要求

- Windows 10/11 或 Windows Server
- Python 3.8+
- 能够 SSH 访问域控 (IPD)
- 能够访问 Bag 数据源 (SMB 共享或本地路径)

### 2. 安装依赖

```powershell
# 安装 Python 依赖
pip install flask flask-cors pyyaml paramiko openpyxl pandas
```

### 3. 配置文件

编辑 `config/pipeline_config.yaml`，注意使用 Windows 路径格式:

```yaml
# SSH 连接配置 (连接域控)
ssh:
  host: "172.31.251.38"      # 域控 IP 地址
  port: 22
  username: "root"
  password: "your_password"
  timeout: 30

# 远程路径配置 (域控上的路径，保持 Linux 格式)
remote:
  data_root: "/opt/update/vlm_bag"
  vlm_eval_script: "/opt/update/vlm_eval.py"

# 本地路径配置 (Windows 服务器上的路径)
# 使用正斜杠或双反斜杠
local:
  results_dir: "C:/vlm_eval/results"
  configs_dir: "C:/vlm_eval/configs"
  batch_queues_dir: "C:/vlm_eval/batch_queues"

# Bag 数据源配置
bag_source:
  type: "local"              # Windows 推荐使用 local
  mount_point: "Z:/bag_data" # 映射的网络驱动器
  # 或使用 UNC 路径
  # mount_point: "//192.168.x.x/share/bag_data"
```

### 4. 创建必要目录

```powershell
# 创建工作目录
mkdir C:\vlm_eval\results
mkdir C:\vlm_eval\configs
mkdir C:\vlm_eval\batch_queues
mkdir C:\vlm_eval\logs
```

### 5. 启动后端服务

```powershell
cd C:\path\to\vlm_eval
python api_server.py
```

后台运行 (PowerShell):
```powershell
Start-Process python -ArgumentList "api_server.py" -WindowStyle Hidden -RedirectStandardOutput "C:\vlm_eval\logs\api.log"
```

### 6. 验证服务

```powershell
# PowerShell
Invoke-WebRequest -Uri "http://localhost:5000/api/v1/health" | Select-Object -ExpandProperty Content

# 或使用 curl (如果已安装)
curl http://localhost:5000/api/v1/health
```

### 7. 设置定时清理 (可选)

使用 Windows 任务计划程序:

1. 打开"任务计划程序"
2. 创建基本任务
3. 触发器: 每天 09:00
4. 操作: 启动程序
   - 程序: `python`
   - 参数: `C:\path\to\vlm_eval\daily_cleanup.py`
   - 起始位置: `C:\path\to\vlm_eval`

### 8. 防火墙配置 (如果前端在其他机器)

```powershell
# 允许 5000 端口入站
New-NetFirewallRule -DisplayName "VLM API" -Direction Inbound -LocalPort 5000 -Protocol TCP -Action Allow
```

---

## 前端部署 (Windows 客户端)

### 场景一：后端在 Ubuntu (需要 SSH 隧道)

#### 1. 安装依赖

```powershell
pip install paramiko
```

#### 2. 配置 SSH 隧道

编辑 `start_tunnel.py`:

```python
HOST = "10.182.99.70"    # Ubuntu 服务器 IP
USER = "im"              # SSH 用户名
PASS = "your_password"   # SSH 密码
LOCAL_PORT = 5000
REMOTE_PORT = 5000
```

#### 3. 配置前端 API 地址

编辑 `vlm_eval_dashboard/js/config.js`:

```javascript
API_BASE_URL: 'http://localhost:5000'
```

#### 4. 启动服务

```powershell
# 终端1: 启动 SSH 隧道
cd C:\path\to\vlm_eval
python start_tunnel.py

# 终端2: 启动前端 HTTP 服务器
cd C:\path\to\vlm_eval\vlm_eval_dashboard
python -m http.server 8080
```

#### 5. 访问前端

浏览器打开: `http://localhost:8080`

---

### 场景二：后端在 Windows (无需 SSH 隧道，推荐)

#### 1. 配置前端 API 地址

编辑 `vlm_eval_dashboard/js/config.js`:

```javascript
// 后端与前端同机
API_BASE_URL: 'http://localhost:5000'

// 或后端在其他 Windows 机器
API_BASE_URL: 'http://<后端IP>:5000'
```

#### 2. 启动前端 HTTP 服务器

```powershell
cd C:\path\to\vlm_eval\vlm_eval_dashboard
python -m http.server 8080
```

#### 3. 访问前端

浏览器打开: `http://localhost:8080`

---

## 部署方案对比

| 方案 | 后端位置 | 前端位置 | 需要 SSH 隧道 | 复杂度 | 推荐场景 |
|------|----------|----------|---------------|--------|----------|
| A | Ubuntu | Windows | 是 | 高 | 已有 Linux 服务器 |
| B | Windows | 同一台 Windows | 否 | 低 | 单机使用 |
| C | Windows | 另一台 Windows | 否 | 中 | 多人共享后端 |

---

## 快速部署脚本

项目包含 `quick_deploy.py` 脚本，可以快速将本地代码部署到 Ubuntu 服务器:

```powershell
# 编辑 quick_deploy.py 中的连接信息
python quick_deploy.py
```

此脚本会:
1. 上传更新的 Python 文件到服务器
2. 上传前端文件
3. 重启 API 服务

---

## API 接口说明

### 健康检查
```
GET /api/v1/health
```

### 任务管理
```
GET  /api/v1/results/list          # 获取任务列表
GET  /api/v1/results/<task_id>     # 获取任务详情
POST /api/v1/task/create           # 创建任务
POST /api/v1/task/<task_id>/stop   # 停止任务
```

### 批量任务
```
GET  /api/v1/batch/list                    # 获取批量任务列表
GET  /api/v1/batch/<batch_id>/status       # 获取批量任务状态
POST /api/v1/batch/create                  # 创建批量任务
POST /api/v1/batch/<batch_id>/control      # 控制批量任务 (暂停/继续/取消)
```

### 存储管理
```
GET  /api/v1/storage/info          # 获取域控存储信息
GET  /api/v1/storage/bags          # 列出域控上的 Bag
POST /api/v1/storage/bags/delete   # 删除域控上的 Bag
```

### 配置
```
GET  /api/v1/config/modules        # 获取模型配置
GET  /api/v1/config/prompts        # 获取提示词列表
GET  /api/v1/bags/list             # 获取 Bag 列表
```

---

## 常见问题

### Q1: 前端无法连接 API

**Ubuntu 后端检查项:**
1. SSH 隧道是否启动 (`python start_tunnel.py`)
2. Ubuntu 服务器上 API 是否运行 (`curl http://localhost:5000/api/v1/health`)
3. 前端 HTTP 服务器是否启动
4. 浏览器是否访问 `http://localhost:8080` (不是直接打开 HTML 文件)

**Windows 后端检查项:**
1. 后端 API 是否运行 (`python api_server.py`)
2. 防火墙是否放行 5000 端口
3. `config.js` 中 API_BASE_URL 是否正确
4. 浏览器是否访问 `http://localhost:8080`

### Q2: 批量任务每个 Bag 单独一批

**原因:** 域控磁盘空间不足，或 `reserve_space_gb` 设置过大

**解决:**
1. 清理域控数据: 前端 -> 批量任务 -> 域控数据管理 -> 删除不需要的 Bag
2. 检查 `api_server.py` 中 `reserve_space_gb` 默认值 (建议 5.0)

### Q3: SSH 连接失败

**检查项:**
1. 网络是否可达: `ping <server_ip>`
2. SSH 端口是否开放: `telnet <server_ip> 22`
3. 用户名密码是否正确
4. 防火墙是否放行

### Q4: 推理任务一直卡住

**检查项:**
1. 域控推理进程是否正常: SSH 到域控执行 `ps aux | grep vlm_eval`
2. 查看推理日志
3. 检查域控磁盘空间

### Q5: Windows 后端无法访问 Bag 数据

**检查项:**
1. 网络驱动器是否已映射
2. UNC 路径是否可访问: 资源管理器中输入 `\\192.168.x.x\share`
3. 用户权限是否足够

---

## 注意事项

1. **Ubuntu 后端**: 每次重启 Windows 客户端后，需要重新启动 SSH 隧道
2. **Windows 后端**: 无需 SSH 隧道，配置更简单
3. **定时清理**会在每天早上 9 点自动删除前一天 9 点之前的数据
4. **批量任务**会根据域控可用空间自动分批执行
5. **提示词模板**存放在 `prompts/` 目录下，分为 `xl` 和 `lrb` 两种类型

---

## 技术支持

如有问题，请检查:
1. 后端日志:
   - Ubuntu: `/tmp/vlm_api.log`
   - Windows: `C:\vlm_eval\logs\api.log`
2. 定时清理日志: `logs/daily_cleanup.log`
3. 浏览器开发者工具 (F12) 的 Console 和 Network 面板
