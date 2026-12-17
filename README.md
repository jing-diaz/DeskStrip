# DeskStrip

用 DecoKee QUAKE 桌面副屏切换 AI 助手、说话输入文字，也能查看天气、管理日程和调节音量。适用于 Windows x64，语音识别在电脑本地完成。

**[下载 Windows 免安装版](https://github.com/jing-diaz/DeskStrip/releases/latest/download/DeskStrip-Windows-x64.zip)** · [查看版本说明](https://github.com/jing-diaz/DeskStrip/releases/latest)

![DeskStrip 智能体界面，天气为示例数据](docs/panel.png)

![日常页六条日程，使用模拟数据](docs/daily.png)

## 连接和启动

1. 将 QUAKE 的 HDMI 视频线和 USB 数据线都接到电脑。按 Win + P 选择「扩展」。Windows 显示设置里应当能看到 DK-QUAKE。仅有旋钮或灯光响应时，先检查 HDMI 接口。
2. 下载上面的免安装版，完整解压到可写目录。GitHub 的 Source code 压缩包不含运行环境和语音模型。
3. 退出占用设备的 DK-Suite，双击 `Start.cmd`。无需单独安装 Python。可用 `Preview.cmd` 预览布局。右上角三点或右键可选屏幕，画面倒置时按 R 翻转。
4. 右键选择麦克风。QUAKE 的麦克风可能显示为 USB PnP Audio Device。先在空白输入框试录，确认录到正确的设备。
5. 如果触摸无响应，退出程序后双击 `TouchTest.cmd`，逐个轻点四个圆心，看到校准成功后重启。已有校准可继续使用。

## 常用操作

| 想做什么 | 怎么操作 |
| --- | --- |
| 在当前窗口说话输入 | 点进输入框，长按旋钮，看到录音提示后说话，松开转写 |
| 换一个智能体 | 在智能体页旋转旋钮选中卡片，单击开始录音，再按一次结束 |
| 发送文字 | 核对输入框，显示「单击发送」时按一下。长按可取消待发送状态并保留文字 |
| 调音量 | 在最右侧按钮列上下滑动，轻点「控制」下方的「静音」切换扬声器静音 |
| 切换页面 | 轻点右侧「智能体」「日常」「控制」，或左右滑动 |
| 查看天气与日程 | 点左侧时钟设置城市。日常页可编辑当天日程和使用专注计时器 |
| 控制硬件 | 在控制页调节亮度和灯效。具体效果取决于固件 |

## 支持的设备与应用

- 针对 DecoKee QUAKE 设计，使用 4:1 横向布局，支持识别 1920×480、2880×720 及对应竖向分辨率。其他副屏的旋钮、触控和灯效未验证。
- 预置 Codex、T3 Code、千问办公、WorkBuddy。点「＋ 管理」或运行 `Manage.cmd` 添加、排序或隐藏应用。每页四张卡片，上下滑动卡片区翻页。
- 独立应用建议绑定完整 EXE 路径，勾选「按程序匹配，忽略对话标题」。浏览器和终端可补充标题关键词，无法直接切换同一窗口内的后台标签。
- 确认发送默认在 T3 Code 使用 Ctrl+Enter，其他应用使用 Enter。可为每个应用单独设置粘贴和发送键，或只复制。终端中的 Enter 可能执行命令，请先核对。

## 语音与隐私

SenseVoice 在本地转写，无需 API 密钥。默认按需录音。右键开启「极速语音模式」后，本次运行期间麦克风常开，内存循环保留最近 0.8 秒声音，开始录音时一并转写。退出或关闭模式即停止预录。

转写结果会进入系统剪贴板，可能被剪贴板历史保留。窗口或焦点变化时程序会尝试退回仅复制。浏览器内不同输入框可能共用焦点，请勿在敏感窗口使用。设置天气城市后，每半小时向 [Open-Meteo](https://open-meteo.com/) 请求天气，清空城市可关闭。

## 更新

退出程序，将新版完整解压到新目录，双击 `Start.cmd`。同一 Windows 用户的智能体配置和触摸校准保存在本机。更换 USB 接口后如录音异常，请重新选择麦克风。

DeskStrip 是独立的第三方工具。参考 [DecoKeeAI](https://github.com/DecoKeeAI/DecoKeeAI) 和 [QUAKE 协议资料](https://github.com/ramarivera/decokee-quake-fw/blob/main/docs/PROTOCOL.md)。语音使用 [SenseVoice](https://github.com/FunAudioLLM/SenseVoice) 和 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)，第三方许可信息见免安装包内的 runtime 和 sensevoice 目录。

## 日常页和日程来源

点「＋」编辑本地日程，每行一项。可以写「09:30-10:30 项目评审」「14:00 回访」或不带时间的待办。省略结束时间时按 30 分钟计算。面板显示六项，优先展示进行中和接下来的安排，点「今日日程」查看全部。点单条查看详情，有 HTTPS 会议链接时可确认入会。提前五分钟的提示音可在「来源」中关闭。

新版免安装包已含依赖。从源码运行时，请使用 Python 3.11，在运行应用的同一环境安装依赖 `python -m pip install -r requirements.txt`。旧免安装包需同时更新运行时依赖。Windows 正常模式使用当前账户的 DPAPI 加密保存各来源配置、授权和当日缓存。预览模式不读取已保存的来源，新增来源仅本次有效。

点「来源」→「添加日程来源」。外部数据均为只读，默认每五分钟刷新，也可在来源菜单手动刷新、重新授权或移除。同步失败时保留当日缓存，跨天不再展示旧缓存。同标题、同开始时间、同全天类型的记录合并，优先保留带入会链接的记录。移除来源会清除本机记录，平台授权可在对应账号的应用管理中撤销。

- **ICS** 支持本地文件、HTTPS 或 webcal 订阅，包含重复日程。订阅地址可能带访问凭据，请勿公开。
- **JSON 文件和 API** 支持 UTF-8 JSON 单个对象、数组或含 events 数组的对象。API 使用 GET，可选 Bearer Token。远端使用 HTTPS，本机允许 HTTP。时间使用 ISO 8601，带偏移量时换算成本地时间，只有日期表示全天。示例日期请换成当天。
- **Outlook** 在 Microsoft Entra 注册桌面应用，选择适用的账户类型，添加移动和桌面应用回调 `http://localhost` 及 Microsoft Graph 委托权限 `Calendars.Read`。输入应用程序 ID 并在浏览器授权。读取默认日历。参考 [MSAL 桌面登录](https://learn.microsoft.com/en-us/python/api/msal/msal.application.publicclientapplication) 和 [Graph 日历视图](https://learn.microsoft.com/en-us/graph/api/calendar-list-calendarview?view=graph-rest-1.0)。
- **飞书** 使用自己管理的自建应用，启用 `calendar:calendar:readonly` 和 `offline_access`，配置回调 `http://127.0.0.1:18763/callback`，完成组织所需的发布和审批。在本人受信任的电脑上输入 App ID 和 App Secret，浏览器授权后读取主日历。不要将应用密钥打包分发。参考 [飞书授权码](https://open.feishu.cn/document/store-app-development/development-configuration/authenticate-and-authorize/get-authorization-code) 和 [日程视图](https://open.feishu.cn/document/calendar-v4/calendar-event/instance_view)。

```json
[
  {
    "title": "项目评审",
    "start": "2026-12-17T14:00:00+08:00",
    "end": "2026-12-17T15:00:00+08:00",
    "source": "个人助手",
    "color": "#3370FF",
    "url": "https://example.org/meeting"
  }
]
```
