# 云端 HTTPS 部署指南（手机随时随地学韩语）

通过 Docker 部署到支持免费 HTTPS 的云平台后，你可以在**手机任何网络（4G/5G/任意 Wi-Fi）**打开 KoriLoop，并且因为具备完整 **`https://`**，手机浏览器会原生放行麦克风录音，同时支持“添加到主屏幕”获得类 APP 体验。

---

## 方案 A：Hugging Face Spaces（推荐，免费 2 核 16GB 内存 + 自动 HTTPS）

### 第 1 步：创建 Docker Space
1. 登录 [Hugging Face](https://huggingface.co/)，点击右上角 **New Space**。
2. 填写信息：
   - **Space name**：`koriloop`
   - **SDK**：选择 **Docker** → 模板选 **Blank**
   - **Hardware**：免费 **CPU basic (2 vCPU · 16 GB RAM)** 即可流畅运行 `faster-whisper (small)`
   - **Visibility**：
     - 选 **Private**（仅自己登录 HF 账号可见，最私密），或
     - 选 **Public**（无需每次在手机登录 HF，配合下面的 `KORILOOP_ACCESS_TOKEN` 同样保护你的 API Key，且可以把网址挂到 GitHub 仓库右侧 **About → Website**）。

### 第 2 步：配置环境变量（Secrets，绝不暴露 API Key）
进入 Space 的 **Settings → Variables and secrets → New secret**，添加以下 **Secrets**：

| Secret 名称 | 必填 | 示例值 | 作用 |
|---|---|---|---|
| `DEEPSEEK_API_KEY` | 必填 | `sk-...` | 你的 DeepSeek 密钥（只存云端 Secret，不进代码库） |
| `KORILOOP_ACCESS_TOKEN` | **强烈建议** | 自定义强口令 | 网页访问口令锁，防止陌生人消耗你的 DeepSeek 额度；手机输入一次记住 30 天 |
| `WHISPER_MODEL` | 可选 | `small`（默认） | 也可填 `base` 进一步提速 |

### 第 3 步：推送代码到 Space
在本地 `koriloop` 目录执行一次（把 `<你的HF用户名>` 替换掉；首次推送时 HF 需要使用带 `write` 权限的 HF Access Token 作为密码）：

```powershell
git remote add hf https://huggingface.co/spaces/<你的HF用户名>/koriloop
git push hf main
```

> 如果你的 Space 已经由网页初始化带了 `README.md` 头部，在 Space 仓库的 `README.md` 最顶部保持如下配置即可（无需修改代码）：
> ```yaml
> ---
> title: KoriLoop
> sdk: docker
> app_port: 7860
> ---
> ```

等待 2–4 分钟构建完成后，点击顶部网址（形如 `https://<你的HF用户名>-koriloop.hf.space`）即可打开！

### 第 4 步：手机上像 APP 一样使用
1. 手机浏览器打开 `https://<你的HF用户名>-koriloop.hf.space`；
2. 输入你设置的 `KORILOOP_ACCESS_TOKEN` 解锁一次；
3. 浏览器菜单点 **添加到主屏幕（Add to Home Screen）**，即可从桌面图标全屏打开、直接按住说话录音练韩语。

---

## 数据持久化与多端同步说明

- **免费容器休眠机制**：Hugging Face 免费 Space 在连续 48 小时无访问后会休眠，重启/重新构建时容器本地 `/app/data/koriloop.db` 会重置。
- **零成本解决方案**：打开网页 **设置 → 学习进度备份与云端同步**，随时点击 **导出学习进度 (.json)** 保存到手机/电脑（文件不含 API Key），需要恢复或想在电脑与手机间同步进度时点击 **导入学习进度 (.json)** 即可无损还原错题本、SRS 间隔和对话记录。
- 如果想彻底免手动备份，可在 HF Space Settings 挂载 Persistent Storage，或把同一份 `Dockerfile` 部署到自带持久化卷的平台（如 Render / Zeabur / Railway / 自有 VPS）。

---

## 方案 B：国内免代理直连平台（同一份 Dockerfile 通用）

如果手机端不想挂代理直连，也可以把本 GitHub 仓库直接导入 **Zeabur / Render / Koyeb / 阿里云或腾讯云轻量服务器**（均自动识别根目录 `Dockerfile` 和 `$PORT` 环境变量），同样设置 `DEEPSEEK_API_KEY` 与 `KORILOOP_ACCESS_TOKEN` 即可。
