# 2026-12-23 · 共享 Web 跨端视觉验收

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD 9e25e5d。接续 [#156 正式配对](2026-12-23-156-production-amf1-pair.md)。用户要求云/PC 几乎一模一样，保留已验证行为，使用隔离测试、不碰生产或真实历史。

## 改动与决定

- `research/clients/web_shared_pc161_fixture.py` 用两个随机回环端口、新临时目录、新证书和合成凭据提供云/电脑真监听；生成端和音频使用确定的假模型和合成 PCM。`web_shared_pc161_edge.mjs` 在静音、临时 Edge 内分别测量桌面/窄屏登录、舞台、设置、日程、历史；用截图维度、计算后样式、布局和行为断言交叉验证。

## 验证与限制

- Windows / Ubuntu WSL 各自 `python -B -m unittest tests.test_web_shared_pc161_accessibility -q` 3/3；三种静态页（云、电脑无 ASR、有 ASR）无重复 ID 或悬空无障碍引用。首轮发现电脑登录卡矮 36px，#159 修正空状态文字占位；重跑两端登录/舞台/日程/历史/设置 × 1280×820、390×844 共 20 张真实 Edge 截图，主 CSS HTTP 响应 31,481 字节、SHA-256 `d9c6f49a8bfda51e229739e876f861d621ae6eebd76ea124ed5599e6ba563fd6` 一致。66 个可比几何量最大差 0px，24 个元素的颜色、字体、圆角和显示类型相同。通过 `--keep-evidence` 可保留合成截图；可选 `python -m research.clients.web_shared_pc161_pixels <截图目录> --sheet` 用 Pillow 输出并排图。主舞台任一 RGB 通道差 >16 的像素：桌面 0.160%，窄屏 0.408%；设置页功能差异未要求逐像素相等。

- `node research/clients/web_shared_pc161_edge.mjs --local-role --behavior-only`：真实 Edge 在隔离框内选择本机 .av86，然后以受信鼠标点加载，真实 Cubism 报就绪。真实 PC HTTPS 路由完成登录、日程增添/刷新持久、工作跟进切换、模型和同步状态、普通问答/记录、本地合成 PCM 实际播放、Esc 停止、私密后清除角色与字幕、注销。外部请求 0、页面脚本异常 0。
- `node research/clients/web_shared_pc161_edge.mjs --remember-role --behavior-only`：曾发现「清除记住的角色」显示但被静态 disabled，#160 r2 依授权范围显式启用已修复。复测真包确认、同名新登录自动恢复真 Core、真实点击清除后浏览器缓存计数 0、再次同名登录无角色框且不请求角色路径。外部请求 0、页面脚本异常 0。早期仅用脚本 click 或单纯键盘时不能替代子框受信操作，其超时不作为渲染缺陷或通过依据。
- 角色包只在隔离临时浏览器中显式选择；截图在选包前完成，不保存角色图、真实库内容、凭据。应用使用合成对话与音频：未验证真模型推理、扬声器听感、物理麦、真实手机、真实同步传输或线上更新。本机后台与生产均未动；旧脚本和未提交修改保留。

## 断点与下一步

- 隔离验收收尾，两个 HTTPS 进程与临时 Edge 用户目录均关闭。使用最终 #160 r2（含清除按钮修正）构建 #162；后续日用 PC 切换由统筹执行。可选 `--keep-evidence` 仅保留隔离页截图；生产部署和成品现场感受另行验收。本记录不授权发布或更新生产。
