VLM 评测系统前端面板
======================

## 文件结构

vlm_eval_dashboard/
├── index.html          # 主页面
├── css/
│   └── style.css      # 样式文件
├── js/
│   ├── config.js      # 配置文件 (API地址等)
│   ├── api.js         # API封装
│   ├── app.js         # 主逻辑
│   └── chart.js       # 图表渲染
└── README.txt         # 本文件


## 使用前配置

1. 打开 js/config.js 文件
2. 修改 API_BASE_URL 为你的 Ubuntu 后端地址:
   
   const CONFIG = {
       API_BASE_URL: 'http://192.168.1.100:5000',  // 改为实际地址
       ...
   };


## 启动方式

### 方式1: 直接打开 (需后端启用CORS)

直接双击 index.html 在浏览器中打开即可。


### 方式2: 本地HTTP服务器

如果遇到跨域问题，可以启动本地HTTP服务器:

```bash
# 使用 Python 3
cd vlm_eval_dashboard
python -m http.server 8080

# 然后访问 http://localhost:8080
```


## Ubuntu 后端启动

在 Ubuntu 上位机上启动 Flask API 服务:

```bash
cd /path/to/vlm_eval
pip install flask flask-cors

# 启动服务
python -c "
from api_input import create_flask_app
from api_output import create_flask_output_routes

app = create_flask_app()
create_flask_output_routes(app)
app.run(host='0.0.0.0', port=5000, debug=False)
"
```

确保防火墙允许 5000 端口:
```bash
sudo ufw allow 5000/tcp
```


## 功能说明

### 配置面板
- 选择模型、数据集、提示词类型
- 支持高级选项: Bag级评测、精确耗时推理、自定义提示词

### 任务列表
- 查看所有评测任务及状态
- 自动刷新 (每10秒)
- 点击"查看"查看详细结果

### 结果详情
- 显示评测指标 (准确率、精确率、召回率等)
- 混淆矩阵可视化
- 图表展示 (柱状图、饼图)
- 下载结果包


## 常见问题

Q: 页面显示"未连接"?
A: 检查 config.js 中的 API_BASE_URL 是否正确，确认 Ubuntu 后端已启动。

Q: 加载模型/数据集失败?
A: 确认后端已添加 CORS 支持，或使用本地HTTP服务器方式打开页面。

Q: 图表不显示?
A: 检查网络是否能访问 Chart.js CDN，或将 chart.js 库下载到本地。
