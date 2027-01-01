# 第一试卷网下载器
![图标](assets/app_icon.png)

基于 **PyQt5 + FluentUI3** 的桌面试卷下载工具，支持 aria2 多线程加速下载、7-Zip 自动解压、试卷管理。

## ✨ 功能特性

- **试卷下载**：从第一试卷网（shijuan1.com）抓取试卷列表，支持按年级、学科、版本筛选
- **aria2 加速**：多线程分片下载（默认 32 连接/分片），断点续传
- **自动解压**：下载完成后自动解压到 `extracted/Unzip/` 目录（未实现）
- **下载列表**：卡片式界面，实时显示进度、速度、状态
- **设置中心**：主题模式（浅色/深色）、主题色、字号、界面缩放、OpenGL 硬件加速、aria2 参数
- **关于页**：带呼吸动画的精美图标展示

## 🖥️ 系统要求

- Windows 10 / 11
- Python 3.8+

## 📦 依赖安装

```powershell
pip install PyQt5 pyqt-fluent-widgets requests beautifulsoup4 pillow
```

## 🚀 快速启动

```powershell
cd e:\python项目\第一试卷网下载器
python main.py
```

## 📁 项目结构

```
第一试卷网下载器/
├── main.py                  # 主程序入口（PyQt5 + FluentUI3）
├── aria2/
│   └── aria2c.exe            # aria2 多线程下载工具
├── 7z.exe / 7z.dll          # 7-Zip 解压工具
├── assets/
│   ├── app_icon.ico         # 应用图标（多尺寸）
│   └── app_icon.png          # 应用图标（256x256）
├── app/
│   ├── config.py            # 配置管理（路径、默认设置）
│   ├── aria2_client.py       # aria2 JSON-RPC 客户端
│   ├── extractor.py          # 7-Zip 解压封装
│   ├── paper_sources.py      # 试卷源抓取（第一试卷网）
│   └── paper_manager.py      # SQLite 试卷元数据管理
├── data/
│   ├── config.json           # 用户配置（自动生成）
│   └── papers.db             # SQLite 数据库（自动生成）
├── downloads/                # 下载目录（自动生成）
└── extracted/
    └── Unzip/               # 解压目录（自动生成）
```

## 🎨 界面说明

### 侧边栏导航

| 页面 | 图标 | 说明 |
|---|---|---|
| 试卷下载 | 📥 | 搜索、筛选、下载试卷 |
| 下载列表 | ☁ | 实时下载进度、速度、状态管理 |
| 关于 | ℹ | 应用信息（带呼吸动画） |
| 设置 | ⚙ | 主题、字号、aria2 参数等 |

### 设置项

| 设置 | 生效方式 |
|---|---|
| 主题模式（浅色/深色/自动） | ✅ 实时生效 |
| 主题颜色 | ✅ 实时生效 |
| 字号大小 | ✅ 实时生效 |
| 界面缩放 | 重启生效 |
| OpenGL 硬件加速 | 重启生效 |
| 同时下载数 | 重启 aria2 生效 |
| 单任务分片数 | 重启 aria2 生效 |
| 每服务器连接数 | 重启 aria2 生效 |
| 下载目录 | 重启生效 |

## 🔧 技术栈

- **GUI**：PyQt5 + PyQt-Fluent-Widgets (FluentUI3)
- **下载**：aria2 1.37（JSON-RPC 多线程）
- **解压**：7-Zip 23
- **数据库**：SQLite
- **爬虫**：requests + BeautifulSoup4

## 📝 数据源

- [第一试卷网](https://www.shijuan1.com/) — 18 万+中小学试卷资源

## 📄 License

MIT License
