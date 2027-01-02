<div align="center">
<img src="https://raw.githubusercontent.com/OthmanAdi/planning-with-files/v3.37.5/media/pwf-winter.webp" alt="Planning with Files. Snow on task_plan.md, findings.md and progress.md" width="100%">
</div>

<br>

<div align="center">
  &nbsp;&nbsp;&nbsp;<a href="https://trendshift.io/repositories/17191" title="Trendshift: #1 daily across all languages, January 6, 2026"><img src="https://trendshift.io/api/badge/trendshift/repositories/17191/daily" alt="Trendshift: #1 Repository of the Day across all languages" width="250" height="55" align="middle"></a>
</div>

<h1 align="center">Planning with Files for coding agents</h1>

<p align="center"><strong>Your agent can forget a requirement and still tell you it’s done.</strong></p>

This open-source planning skill helps **Claude Code, Codex and Cursor** avoid **context drift** and **plan drift**. It saves your goal, corrections and test results in three Markdown files so your agent can pick up the same task after a context reset, a crash or a handoff.

**Before you ship, ask for proof of each fix.** The [optional verification guard](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/skills/planning-with-files/verification.md) flags missing, failed or outdated checks so you can see which requirements still need testing.

<p align="center">
  <a href="#readme-nav-quick-install"><strong>Install the skill</strong></a> ·
  <a href="#readme-nav-before-clear">Try a context reset</a> ·
  <a href="https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/examples/check-handoff/README.md">Test a handoff</a>
</p>

<p align="center">
  <a href="https://github.com/OthmanAdi/planning-with-files/releases/tag/v3.37.5"><img src="https://img.shields.io/badge/release-v3.37.5-176b55" alt="Release v3.37.5"></a> · <a href="#keep-the-final-reply-in-the-plan">Keep the final reply in the plan</a> · <a href="https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/tracked-stop.md">Check a goal at Stop</a>
</p>

<hr>
<h3 align="center">
<a name="sponsor"></a><a name="sponsors--supporters"></a>Sponsors & supporters
</h3>
<table align="center">
<tbody>
<tr>
<!-- sponsor:88api:start -->
<td colspan="2" width="100%" align="center" valign="top"><a name="88api"></a>
<a href="https://88api.net/sign-up?aff=W61C"><img src="https://raw.githubusercontent.com/OthmanAdi/planning-with-files/master/media/88api-wide.png" width="174" alt="88API"></a><br>
<sub><strong><a href="https://88api.net/sign-up?aff=W61C">88API Token Aggregation Platform</a></strong> ·&nbsp;Sponsored · <a href="https://api.88api.net">API&nbsp;endpoint</a></sub>
<details><summary><sub>Sponsor message</sub></summary><sub>Thanks to 88API Token Aggregation Platform for sponsoring this project! 88API is a one-stop multi-model API platform operated by a Hong Kong company, mainly serving developers, creators and AI application users. Through a unified interface it connects text, image, voice and video models, covering common workflows such as AI coding, intelligent translation, content creation, dubbing, image generation and video generation. Providers can be freely added and switched, major international payment methods are supported, invoices are available, and enterprise-grade stable service is provided.</sub></details></td>
<!-- sponsor:88api:end -->
</tr>
<tr>
<!-- sponsor:rapidproxy:start -->
<td width="50%" align="center" valign="top"><a name="rapidproxy"></a>
<a href="https://www.rapidproxy.io/?ref=hma"><img src="https://raw.githubusercontent.com/OthmanAdi/planning-with-files/master/media/rapidproxy-sponsor.webp" width="216" alt="RapidProxy residential proxies"></a><br>
<sub><strong>RapidProxy</strong> · 90M+ residential IPs across 195+ countries, with sticky and rotating sessions, HTTP(S)/SOCKS5, flexible geo-targeting, and non-expiring&nbsp;traffic.<br>
<a href="https://www.rapidproxy.io/?ref=hma">Try RapidProxy</a> with code <strong>RAPID10</strong> for 10% off.</sub></td>
<!-- sponsor:rapidproxy:end -->
<!-- sponsor:byteful:start -->
<td width="50%" align="center" valign="top"><a name="byteful"></a>
<a href="https://byteful.com/?utm_source=github&amp;utm_medium=github-sponsor&amp;utm_campaign=planning_with_files_github_sponsorship"><img src="https://raw.githubusercontent.com/OthmanAdi/planning-with-files/master/media/byteful-sponsor.png" width="240" alt="Byteful proxy services"></a><br>
<sub><strong><a href="https://byteful.com/?utm_source=github&amp;utm_medium=github-sponsor&amp;utm_campaign=planning_with_files_github_sponsorship">Byteful</a></strong> · Ethical residential, mobile, ISP, and datacenter proxies, plus scraping and AI automation tools.<br>
Use code <strong>PWF10</strong>: 10% off residential proxies.</sub></td>
<!-- sponsor:byteful:end -->
</tr>
<tr>
<!-- sponsor:ip2location:start -->
<td colspan="2" width="100%" align="center" valign="middle"><a name="ip2location"></a>
<a href="https://www.ip2location.io" rel="sponsored"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/OthmanAdi/planning-with-files/master/media/ip2location-dark.svg"><img src="https://cdn.ip2location.io/assets/img/logo-sm.png" alt="IP2Location.io" width="160"></picture></a><br>
<strong>IP2Location.io</strong> · Fast, reliable IP geolocation, proxy detection, and domain WHOIS APIs built for developers and AI agents. Includes an official MCP server, multi-language SDKs, and a free tier to get started in minutes. <strong><a href="https://www.ip2location.io" rel="sponsored">Try&nbsp;IP2Location.io</a></strong> <sub>·&nbsp;Sponsored</sub></td>
<!-- sponsor:ip2location:end -->
</tr>
<tr>
<!-- oss-support:neon:start -->
<td width="50%" align="center" valign="middle">
<a href="https://neon.com"><img src="https://raw.githubusercontent.com/OthmanAdi/planning-with-files/master/media/neon-logo.svg" alt="Neon" width="56"></a><br>
<sub>Infrastructure credits from the Neon Open Source Program.</sub></td>
<!-- oss-support:neon:end -->
<!-- oss-support:coderabbit:start -->
<td width="50%" align="center" valign="middle">
<sub><strong>CodeRabbit</strong><br>
OSS code review support: <a href="https://www.coderabbit.ai/oss">CodeRabbit’s open-source program</a>.</sub></td>
<!-- oss-support:coderabbit:end -->
</tr>
</tbody>
</table>

---

<a name="how-does-planning-with-files-stop-an-ai-agent-from-losing-the-plan"></a>

## How do you keep AI coding agents from forgetting requirements?

Save each requirement with a check that would fail if the agent missed it. Keep that record in your project so you can inspect it, switch agents or resume after `/clear`. On supported hosts, active hooks bring the selected plan back into the conversation.

| What can go wrong | What to keep on disk | What to ask the agent |
|---|---|---|
| **Context drift**. The conversation gets long and the agent forgets a constraint. | `task_plan.md` holds the goal, constraints and next step. | “What must still be true after this change?” |
| **Plan drift**. A new request silently replaces an earlier one. | `findings.md` records decisions and the reasons behind them. | “Which earlier requirements still apply?” |
| **Hallucinated completion**. The agent reports success with missing or stale tests. | `progress.md` records what ran, what failed and which version was checked. | “Show me the result for each requirement on the current files.” |

Use the [optional verification guard](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/skills/planning-with-files/verification.md) to check whether recorded evidence is current. You still need to choose tests that cover the actual risks. Automatic recovery reads project planning files only. Reading earlier session records requires an explicit request. [Choose a history source](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/skills/planning-with-files/reference.md#local-session-history) on shared installations.

The skill works across 60+ agents through the Agent Skills standard. Native integrations include Claude Code, Codex CLI, Qoder CLI, Pi, Hermes Agent, OpenCode, and DeepSeek Harness.

<p align="center">
  <a href="https://skills.sh/othmanadi/planning-with-files" title="Installs across this repository on skills.sh"><img src="https://skills.sh/b/othmanadi/planning-with-files" alt="Repository installs on skills.sh"></a>
  <a href="https://github.com/OthmanAdi/planning-with-files"><img src="https://img.shields.io/github/stars/OthmanAdi/planning-with-files?style=flat&amp;color=yellow" alt="GitHub stars"></a>
  <a href="https://github.com/OthmanAdi/planning-with-files/actions/workflows/tests.yml?query=branch%3Amaster"><img src="https://github.com/OthmanAdi/planning-with-files/actions/workflows/tests.yml/badge.svg?branch=master" alt="Test status on master"></a>
  <a href="https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/LICENSE"><img src="https://img.shields.io/github/license/OthmanAdi/planning-with-files?style=flat" alt="MIT license"></a>
</p>

<p align="center">
  <a href="#readme-nav-long-running">Long-running tasks</a> ·
  <a href="#readme-nav-hosts">First-class hosts</a> ·
  <a href="https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/installation.md">Full installation guide</a> ·
  <a href="https://github.com/OthmanAdi/planning-with-files/releases/latest">Latest release (v3.37.5)</a> ·
  <a href="https://github.com/OthmanAdi/planning-with-files/pulls?q=is%3Apr+is%3Amerged">Merged pull requests</a>
</p>

## Contributors

Code, documentation, and issue contributors. Select a portrait to open a GitHub profile or archived credit. [Full credits](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/CONTRIBUTORS.md).

<!-- contributor-portraits:start -->
<p align="center">
  <a href="https://github.com/Maremic" title="@Maremic"><img src="https://github.com/Maremic.png?size=56" width="48" height="48" alt="@Maremic"></a>
  <a href="https://github.com/Marcello00921" title="@Marcello00921"><img src="https://github.com/Marcello00921.png?size=56" width="48" height="48" alt="@Marcello00921"></a>
  <a href="https://github.com/fireheartjerry" title="@fireheartjerry"><img src="https://github.com/fireheartjerry.png?size=56" width="48" height="48" alt="@fireheartjerry"></a>
  <a href="https://github.com/iskhakovzak" title="@iskhakovzak"><img src="https://github.com/iskhakovzak.png?size=56" width="48" height="48" alt="@iskhakovzak"></a>
  <a href="https://github.com/kami-io" title="@kami-io"><img src="https://github.com/kami-io.png?size=56" width="48" height="48" alt="@kami-io"></a>
  <a href="https://github.com/tryu-ai" title="@tryu-ai"><img src="https://github.com/tryu-ai.png?size=56" width="48" height="48" alt="@tryu-ai"></a>
  <a href="https://github.com/zhengqiuyang" title="@zhengqiuyang"><img src="https://github.com/zhengqiuyang.png?size=56" width="48" height="48" alt="@zhengqiuyang"></a>
  <a href="https://github.com/mmoore950" title="@mmoore950"><img src="https://github.com/mmoore950.png?size=56" width="48" height="48" alt="@mmoore950"></a>
  <a href="https://github.com/gu-xionghong" title="@gu-xionghong"><img src="https://github.com/gu-xionghong.png?size=56" width="48" height="48" alt="@gu-xionghong"></a>
  <a href="https://github.com/lutaria" title="@lutaria"><img src="https://github.com/lutaria.png?size=56" width="48" height="48" alt="@lutaria"></a>
  <a href="https://github.com/ahad-hossin" title="@ahad-hossin"><img src="https://github.com/ahad-hossin.png?size=56" width="48" height="48" alt="@ahad-hossin"></a>
  <a href="https://github.com/johannesduman" title="@johannesduman"><img src="https://github.com/johannesduman.png?size=56" width="48" height="48" alt="@johannesduman"></a>
  <a href="https://github.com/Oscar-Williams" title="@Oscar-Williams"><img src="https://github.com/Oscar-Williams.png?size=56" width="48" height="48" alt="@Oscar-Williams"></a>
  <a href="https://github.com/0RAJA" title="@0RAJA"><img src="https://github.com/0RAJA.png?size=56" width="48" height="48" alt="@0RAJA"></a>
  <a href="https://github.com/TheoCui-Saulcy" title="@TheoCui-Saulcy"><img src="https://github.com/TheoCui-Saulcy.png?size=56" width="48" height="48" alt="@TheoCui-Saulcy"></a>
  <a href="https://github.com/hyofeng" title="@hyofeng"><img src="https://github.com/hyofeng.png?size=56" width="48" height="48" alt="@hyofeng"></a>
  <a href="https://github.com/Elconde70" title="@Elconde70"><img src="https://github.com/Elconde70.png?size=56" width="48" height="48" alt="@Elconde70"></a>
  <a href="https://github.com/xfurqan0" title="@xfurqan0"><img src="https://github.com/xfurqan0.png?size=56" width="48" height="48" alt="@xfurqan0"></a>
  <a href="https://github.com/TanmayShah29" title="@TanmayShah29"><img src="https://github.com/TanmayShah29.png?size=56" width="48" height="48" alt="@TanmayShah29"></a>
  <a href="https://github.com/shvuuuu" title="@shvuuuu"><img src="https://github.com/shvuuuu.png?size=56" width="48" height="48" alt="@shvuuuu"></a>
  <a href="https://github.com/pma1999" title="@pma1999"><img src="https://github.com/pma1999.png?size=56" width="48" height="48" alt="@pma1999"></a>
  <a href="https://github.com/JowKobal" title="@JowKobal"><img src="https://github.com/JowKobal.png?size=56" width="48" height="48" alt="@JowKobal"></a>
  <a href="https://github.com/RealThanhNguyxn" title="@RealThanhNguyxn"><img src="https://github.com/RealThanhNguyxn.png?size=56" width="48" height="48" alt="@RealThanhNguyxn"></a>
  <a href="https://github.com/lumpen-mya" title="@lumpen-mya"><img src="https://github.com/lumpen-mya.png?size=56" width="48" height="48" alt="@lumpen-mya"></a>
  <a href="https://github.com/martinj2001" title="@martinj2001"><img src="https://github.com/martinj2001.png?size=56" width="48" height="48" alt="@martinj2001"></a>
  <a href="https://github.com/agerescue" title="@agerescue"><img src="https://github.com/agerescue.png?size=56" width="48" height="48" alt="@agerescue"></a>
  <a href="https://github.com/MannXo" title="@MannXo"><img src="https://github.com/MannXo.png?size=56" width="48" height="48" alt="@MannXo"></a>
  <a href="https://github.com/winxtxrgit" title="@winxtxrgit"><img src="https://github.com/winxtxrgit.png?size=56" width="48" height="48" alt="@winxtxrgit"></a>
  <a href="https://github.com/EmadMokhtar" title="@EmadMokhtar"><img src="https://github.com/EmadMokhtar.png?size=56" width="48" height="48" alt="@EmadMokhtar"></a>
  <a href="https://github.com/MbappeWU" title="@MbappeWU"><img src="https://github.com/MbappeWU.png?size=56" width="48" height="48" alt="@MbappeWU"></a>
  <a href="https://github.com/Vyzygota" title="@Vyzygota"><img src="https://github.com/Vyzygota.png?size=56" width="48" height="48" alt="@Vyzygota"></a>
  <a href="https://github.com/littleblacklb" title="@littleblacklb"><img src="https://github.com/littleblacklb.png?size=56" width="48" height="48" alt="@littleblacklb"></a>
  <a href="https://github.com/Amiirhosseini" title="@Amiirhosseini"><img src="https://github.com/Amiirhosseini.png?size=56" width="48" height="48" alt="@Amiirhosseini"></a>
  <a href="https://github.com/AvitalAviv" title="@AvitalAviv"><img src="https://github.com/AvitalAviv.png?size=56" width="48" height="48" alt="@AvitalAviv"></a>
  <a href="https://github.com/DorianZheng" title="@DorianZheng"><img src="https://github.com/DorianZheng.png?size=56" width="48" height="48" alt="@DorianZheng"></a>
  <a href="https://github.com/dubes394" title="@dubes394"><img src="https://github.com/dubes394.png?size=56" width="48" height="48" alt="@dubes394"></a>
  <a href="https://github.com/dylanpulver" title="@dylanpulver"><img src="https://github.com/dylanpulver.png?size=56" width="48" height="48" alt="@dylanpulver"></a>
  <a href="https://github.com/Enard52" title="@Enard52"><img src="https://github.com/Enard52.png?size=56" width="48" height="48" alt="@Enard52"></a>
  <a href="https://github.com/JianweiWangs" title="@JianweiWangs"><img src="https://github.com/JianweiWangs.png?size=56" width="48" height="48" alt="@JianweiWangs"></a>
  <a href="https://github.com/lazyst" title="@lazyst"><img src="https://github.com/lazyst.png?size=56" width="48" height="48" alt="@lazyst"></a>
  <a href="https://github.com/loarland" title="@loarland"><img src="https://github.com/loarland.png?size=56" width="48" height="48" alt="@loarland"></a>
  <a href="https://github.com/luyanfeng" title="@luyanfeng"><img src="https://github.com/luyanfeng.png?size=56" width="48" height="48" alt="@luyanfeng"></a>
  <a href="https://github.com/marcmuon" title="@marcmuon"><img src="https://github.com/marcmuon.png?size=56" width="48" height="48" alt="@marcmuon"></a>
  <a href="https://github.com/mfehlhaber" title="@mfehlhaber"><img src="https://github.com/mfehlhaber.png?size=56" width="48" height="48" alt="@mfehlhaber"></a>
  <a href="https://github.com/mixian939" title="@mixian939"><img src="https://github.com/mixian939.png?size=56" width="48" height="48" alt="@mixian939"></a>
  <a href="https://github.com/msuadOf" title="@msuadOf"><img src="https://github.com/msuadOf.png?size=56" width="48" height="48" alt="@msuadOf"></a>
  <a href="https://github.com/mtuwei" title="@mtuwei"><img src="https://github.com/mtuwei.png?size=56" width="48" height="48" alt="@mtuwei"></a>
  <a href="https://github.com/nazeshinjite" title="@nazeshinjite"><img src="https://github.com/nazeshinjite.png?size=56" width="48" height="48" alt="@nazeshinjite"></a>
  <a href="https://github.com/sean3808" title="@sean3808"><img src="https://github.com/sean3808.png?size=56" width="48" height="48" alt="@sean3808"></a>
  <a href="https://github.com/shouldnotappearcalm" title="@shouldnotappearcalm"><img src="https://github.com/shouldnotappearcalm.png?size=56" width="48" height="48" alt="@shouldnotappearcalm"></a>
  <a href="https://github.com/st01cs" title="@st01cs"><img src="https://github.com/st01cs.png?size=56" width="48" height="48" alt="@st01cs"></a>
  <a href="https://github.com/tingles2233" title="@tingles2233"><img src="https://github.com/tingles2233.png?size=56" width="48" height="48" alt="@tingles2233"></a>
  <a href="https://github.com/Whxuan0701" title="@Whxuan0701"><img src="https://github.com/Whxuan0701.png?size=56" width="48" height="48" alt="@Whxuan0701"></a>
  <a href="https://github.com/wqh17101" title="@wqh17101"><img src="https://github.com/wqh17101.png?size=56" width="48" height="48" alt="@wqh17101"></a>
  <a href="https://github.com/kaichen" title="@kaichen"><img src="https://github.com/kaichen.png?size=56" width="48" height="48" alt="@kaichen"></a>
  <a href="https://github.com/fuahyo" title="@fuahyo"><img src="https://github.com/fuahyo.png?size=56" width="48" height="48" alt="@fuahyo"></a>
  <a href="https://github.com/lasmarois" title="@lasmarois"><img src="https://github.com/lasmarois.png?size=56" width="48" height="48" alt="@lasmarois"></a>
  <a href="https://github.com/aimasteracc" title="@aimasteracc"><img src="https://github.com/aimasteracc.png?size=56" width="48" height="48" alt="@aimasteracc"></a>
  <a href="https://github.com/SaladDay" title="@SaladDay"><img src="https://github.com/SaladDay.png?size=56" width="48" height="48" alt="@SaladDay"></a>
  <a href="https://github.com/murphyXu" title="@murphyXu"><img src="https://github.com/murphyXu.png?size=56" width="48" height="48" alt="@murphyXu"></a>
  <a href="https://github.com/ZWkang" title="@ZWkang"><img src="https://github.com/ZWkang.png?size=56" width="48" height="48" alt="@ZWkang"></a>
  <a href="https://github.com/EListenX" title="@EListenX"><img src="https://github.com/EListenX.png?size=56" width="48" height="48" alt="@EListenX"></a>
  <a href="https://github.com/lincolnwan" title="@lincolnwan"><img src="https://github.com/lincolnwan.png?size=56" width="48" height="48" alt="@lincolnwan"></a>
  <a href="https://github.com/ciberponk" title="@ciberponk"><img src="https://github.com/ciberponk.png?size=56" width="48" height="48" alt="@ciberponk"></a>
  <a href="https://github.com/ttttmr" title="@ttttmr"><img src="https://github.com/ttttmr.png?size=56" width="48" height="48" alt="@ttttmr"></a>
  <a href="https://github.com/mvanhorn" title="@mvanhorn"><img src="https://github.com/mvanhorn.png?size=56" width="48" height="48" alt="@mvanhorn"></a>
  <a href="https://github.com/ebrevdo" title="@ebrevdo"><img src="https://github.com/ebrevdo.png?size=56" width="48" height="48" alt="@ebrevdo"></a>
  <a href="https://github.com/bailob" title="@bailob"><img src="https://github.com/bailob.png?size=56" width="48" height="48" alt="@bailob"></a>
  <a href="https://github.com/as992949791" title="@as992949791"><img src="https://github.com/as992949791.png?size=56" width="48" height="48" alt="@as992949791"></a>
  <a href="https://github.com/shuoxuekeji" title="@shuoxuekeji"><img src="https://github.com/shuoxuekeji.png?size=56" width="48" height="48" alt="@shuoxuekeji"></a>
  <a href="https://github.com/Jinzy" title="@Jinzy"><img src="https://github.com/Jinzy.png?size=56" width="48" height="48" alt="@Jinzy"></a>
  <a href="https://github.com/SomSamantray" title="@SomSamantray"><img src="https://github.com/SomSamantray.png?size=56" width="48" height="48" alt="@SomSamantray"></a>
  <a href="https://github.com/mmychu" title="@mmychu"><img src="https://github.com/mmychu.png?size=56" width="48" height="48" alt="@mmychu"></a>
  <a href="https://github.com/ericshunhinglee-cloud" title="@ericshunhinglee-cloud"><img src="https://github.com/ericshunhinglee-cloud.png?size=56" width="48" height="48" alt="@ericshunhinglee-cloud"></a>
  <a href="https://github.com/ShaunLinTW" title="@ShaunLinTW"><img src="https://github.com/ShaunLinTW.png?size=56" width="48" height="48" alt="@ShaunLinTW"></a>
  <a href="https://github.com/TayfurYldz" title="@TayfurYldz"><img src="https://github.com/TayfurYldz.png?size=56" width="48" height="48" alt="@TayfurYldz"></a>
  <a href="https://github.com/kuei51307-hub" title="@kuei51307-hub"><img src="https://github.com/kuei51307-hub.png?size=56" width="48" height="48" alt="@kuei51307-hub"></a>
  <a href="https://github.com/Dphoshoba" title="@Dphoshoba"><img src="https://github.com/Dphoshoba.png?size=56" width="48" height="48" alt="@Dphoshoba"></a>
  <a href="https://github.com/sunznx" title="@sunznx"><img src="https://github.com/sunznx.png?size=56" width="48" height="48" alt="@sunznx"></a>
  <a href="https://github.com/hzura" title="@hzura"><img src="https://github.com/hzura.png?size=56" width="48" height="48" alt="@hzura"></a>
  <a href="https://github.com/wangxiaodong1021" title="@wangxiaodong1021"><img src="https://github.com/wangxiaodong1021.png?size=56" width="48" height="48" alt="@wangxiaodong1021"></a>
  <a href="https://github.com/sortakool" title="@sortakool"><img src="https://github.com/sortakool.png?size=56" width="48" height="48" alt="@sortakool"></a>
  <a href="https://github.com/lowmiaq-gmail" title="@lowmiaq-gmail"><img src="https://github.com/lowmiaq-gmail.png?size=56" width="48" height="48" alt="@lowmiaq-gmail"></a>
  <a href="https://github.com/webwww123" title="@webwww123"><img src="https://github.com/webwww123.png?size=56" width="48" height="48" alt="@webwww123"></a>
  <a href="https://github.com/killianMei" title="@killianMei"><img src="https://github.com/killianMei.png?size=56" width="48" height="48" alt="@killianMei"></a>
  <a href="https://github.com/GlitterKill" title="@GlitterKill"><img src="https://github.com/GlitterKill.png?size=56" width="48" height="48" alt="@GlitterKill"></a>
  <a href="https://github.com/seathatflowsinourveins" title="@seathatflowsinourveins"><img src="https://github.com/seathatflowsinourveins.png?size=56" width="48" height="48" alt="@seathatflowsinourveins"></a>
  <a href="https://github.com/fd44fdg" title="@fd44fdg"><img src="https://github.com/fd44fdg.png?size=56" width="48" height="48" alt="@fd44fdg"></a>
  <a href="https://github.com/jschmied" title="@jschmied"><img src="https://github.com/jschmied.png?size=56" width="48" height="48" alt="@jschmied"></a>
  <a href="https://github.com/yolo0731" title="@yolo0731"><img src="https://github.com/yolo0731.png?size=56" width="48" height="48" alt="@yolo0731"></a>
  <a href="https://github.com/ziyu4huang" title="@ziyu4huang"><img src="https://github.com/ziyu4huang.png?size=56" width="48" height="48" alt="@ziyu4huang"></a>
  <a href="https://github.com/kcinzgg" title="@kcinzgg"><img src="https://github.com/kcinzgg.png?size=56" width="48" height="48" alt="@kcinzgg"></a>
  <a href="https://github.com/mahdiit" title="@mahdiit"><img src="https://github.com/mahdiit.png?size=56" width="48" height="48" alt="@mahdiit"></a>
  <a href="https://github.com/Dikshj" title="@Dikshj"><img src="https://github.com/Dikshj.png?size=56" width="48" height="48" alt="@Dikshj"></a>
  <a href="https://github.com/2023Anita" title="@2023Anita"><img src="https://github.com/2023Anita.png?size=56" width="48" height="48" alt="@2023Anita"></a>
  <a href="https://github.com/GongYuanCaiJi" title="@GongYuanCaiJi"><img src="https://github.com/GongYuanCaiJi.png?size=56" width="48" height="48" alt="@GongYuanCaiJi"></a>
  <a href="https://github.com/Alonso-li" title="@Fat-Jan, now @Alonso-li"><img src="https://github.com/Alonso-li.png?size=56" width="48" height="48" alt="@Fat-Jan"></a>
  <a href="https://github.com/shunfeng8421" title="@shunfeng8421"><img src="https://github.com/shunfeng8421.png?size=56" width="48" height="48" alt="@shunfeng8421"></a>
  <a href="https://github.com/Skulli485" title="@Skulli485"><img src="https://github.com/Skulli485.png?size=56" width="48" height="48" alt="@Skulli485"></a>
  <a href="https://github.com/carterusedulm2-maker" title="@carterusedulm2-maker"><img src="https://github.com/carterusedulm2-maker.png?size=56" width="48" height="48" alt="@carterusedulm2-maker"></a>
  <a href="https://github.com/gauravvojha" title="@gauravvojha"><img src="https://github.com/gauravvojha.png?size=56" width="48" height="48" alt="@gauravvojha"></a>
  <a href="https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/CONTRIBUTORS.md" title="@CleanDev-Fix, archived credit"><img src="https://github.com/identicons/CleanDev-Fix.png" width="48" height="48" alt="@CleanDev-Fix"></a>
  <a href="https://github.com/bmyury" title="@bmyury"><img src="https://github.com/bmyury.png?size=56" width="48" height="48" alt="@bmyury"></a>
  <a href="https://github.com/oaabahussain" title="@oaabahussain"><img src="https://github.com/oaabahussain.png?size=56" width="48" height="48" alt="@oaabahussain"></a>
  <a href="https://github.com/gavinlinasd" title="@gavinlinasd"><img src="https://github.com/gavinlinasd.png?size=56" width="48" height="48" alt="@gavinlinasd"></a>
  <a href="https://github.com/xiaolai" title="@xiaolai"><img src="https://github.com/xiaolai.png?size=56" width="48" height="48" alt="@xiaolai"></a>
  <a href="https://github.com/githubYiheng" title="@githubYiheng"><img src="https://github.com/githubYiheng.png?size=56" width="48" height="48" alt="@githubYiheng"></a>
  <a href="https://github.com/09ashishkapoor" title="@09ashishkapoor"><img src="https://github.com/09ashishkapoor.png?size=56" width="48" height="48" alt="@09ashishkapoor"></a>
  <a href="https://github.com/shawnli1874" title="@shawnli1874"><img src="https://github.com/shawnli1874.png?size=56" width="48" height="48" alt="@shawnli1874"></a>
  <a href="https://github.com/Leon-Algo" title="@Leon-Algo"><img src="https://github.com/Leon-Algo.png?size=56" width="48" height="48" alt="@Leon-Algo"></a>
  <a href="https://github.com/YSAA1" title="@YSAA1"><img src="https://github.com/YSAA1.png?size=56" width="48" height="48" alt="@YSAA1"></a>
  <a href="https://github.com/kevinaimonster" title="@kevinaimonster"><img src="https://github.com/kevinaimonster.png?size=56" width="48" height="48" alt="@kevinaimonster"></a>
  <a href="https://github.com/wd041216-bit" title="@wd041216-bit"><img src="https://github.com/wd041216-bit.png?size=56" width="48" height="48" alt="@wd041216-bit"></a>
  <a href="https://github.com/popey" title="@popey"><img src="https://github.com/popey.png?size=56" width="48" height="48" alt="@popey"></a>
  <a href="https://github.com/jonthebeef" title="@jonthebeef"><img src="https://github.com/jonthebeef.png?size=56" width="48" height="48" alt="@jonthebeef"></a>
  <a href="https://github.com/codelyc" title="@codelyc"><img src="https://github.com/codelyc.png?size=56" width="48" height="48" alt="@codelyc"></a>
  <a href="https://github.com/Guozihong" title="@Guozihong"><img src="https://github.com/Guozihong.png?size=56" width="48" height="48" alt="@Guozihong"></a>
  <a href="https://github.com/fahmyelraie" title="@fahmyelraie"><img src="https://github.com/fahmyelraie.png?size=56" width="48" height="48" alt="@fahmyelraie"></a>
  <a href="https://github.com/olgasafonova" title="@olgasafonova"><img src="https://github.com/olgasafonova.png?size=56" width="48" height="48" alt="@olgasafonova"></a>
  <a href="https://github.com/AZLabsAI" title="@AZLabsAI"><img src="https://github.com/AZLabsAI.png?size=56" width="48" height="48" alt="@AZLabsAI"></a>
  <a href="https://github.com/raykuo998" title="@raykuo998"><img src="https://github.com/raykuo998.png?size=56" width="48" height="48" alt="@raykuo998"></a>
  <a href="https://github.com/gydx6" title="@gydx6"><img src="https://github.com/gydx6.png?size=56" width="48" height="48" alt="@gydx6"></a>
  <a href="https://github.com/waynelee2048" title="@waynelee2048"><img src="https://github.com/waynelee2048.png?size=56" width="48" height="48" alt="@waynelee2048"></a>
  <a href="https://github.com/tobrun" title="@tobrun"><img src="https://github.com/tobrun.png?size=56" width="48" height="48" alt="@tobrun"></a>
  <a href="https://github.com/markocupic024" title="@markocupic024"><img src="https://github.com/markocupic024.png?size=56" width="48" height="48" alt="@markocupic024"></a>
  <a href="https://github.com/tt-a1i" title="@tt-a1i"><img src="https://github.com/tt-a1i.png?size=56" width="48" height="48" alt="@tt-a1i"></a>
  <a href="https://github.com/Emin017" title="@Emin017"><img src="https://github.com/Emin017.png?size=56" width="48" height="48" alt="@Emin017"></a>
  <a href="https://github.com/TomXPRIME" title="@TomXPRIME"><img src="https://github.com/TomXPRIME.png?size=56" width="48" height="48" alt="@TomXPRIME"></a>
  <a href="https://github.com/DLI1996" title="@DLI1996"><img src="https://github.com/DLI1996.png?size=56" width="48" height="48" alt="@DLI1996"></a>
  <a href="https://github.com/Stephen-abc" title="@Stephen-abc"><img src="https://github.com/Stephen-abc.png?size=56" width="48" height="48" alt="@Stephen-abc"></a>
  <a href="https://github.com/igorcosta" title="@igorcosta"><img src="https://github.com/igorcosta.png?size=56" width="48" height="48" alt="@igorcosta"></a>
  <a href="https://github.com/Yigtwxx" title="@Yigtwxx"><img src="https://github.com/Yigtwxx.png?size=56" width="48" height="48" alt="@Yigtwxx"></a>
  <a href="https://github.com/RioTheGreat-ai" title="@RioTheGreat-ai"><img src="https://github.com/RioTheGreat-ai.png?size=56" width="48" height="48" alt="@RioTheGreat-ai"></a>
  <a href="https://github.com/kmichels" title="@kmichels"><img src="https://github.com/kmichels.png?size=56" width="48" height="48" alt="@kmichels"></a>
  <a href="https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/CONTRIBUTORS.md" title="@voidborne-d, archived credit"><img src="https://github.com/identicons/voidborne-d.png" width="48" height="48" alt="@voidborne-d"></a>
  <a href="https://github.com/Kiddo4993" title="@Kiddo4993"><img src="https://github.com/Kiddo4993.png?size=56" width="48" height="48" alt="@Kiddo4993"></a>
</p>
<!-- contributor-portraits:end -->

<a id="readme-nav-quick-install"></a>

## Quick Install

For the **Pi extension**, run `pi install npm:planning-with-files`. Use `/plan-status` to review the selected plan. Hooks stay passive until you approve it with `/plan-execute`. See the [Pi setup guide](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/pi-agent.md).

For the **standalone skill**, run

```bash
npx skills add OthmanAdi/planning-with-files --skill planning-with-files -g
```

Ask your agent to use Planning with Files for a task. When you return, ask it to open the same plan, identify the last check that still applies and tell you the next step.

With the **Claude Code plugin**, start or resume with `/planning-with-files:plan`. Check progress with `/planning-with-files:status`. The standalone skill uses the same files without the plugin commands.

[Installation by host](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/installation.md) · [Command guide](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/README.md#commands) · [Try a context reset](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/examples/file-only-recovery/README.md)

---

<a id="readme-nav-before-clear"></a>

## Before and after /clear

After `/clear`, a new session can read the selected project files and continue from the last recorded step. Automatic recovery uses the project files alone. Reading local session records requires an explicit request.

<p align="center">
  <a href="https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/media/pwf-context-story-v1.mp4"><img src="https://raw.githubusercontent.com/OthmanAdi/planning-with-files/v3.37.5/media/pwf-context-story-v1.gif" alt="Illustrated workflow: planning files preserve the task state through a context reset" width="760"></a>
</p>

<a id="readme-nav-long-running"></a>

## Built for long-running agent tasks

Suppose your agent checked a package README, edited the source and lost its session during the next check. The earlier pass belongs to the old file. A useful handoff tells the next agent exactly what needs another run.

| In the project | What the next agent can learn |
|---|---|
| `task_plan.md` | Which phase is open and what to do next |
| `findings.md` | Why the package README is generated from the source |
| `progress.md` | Which revision passed and which attempt was interrupted |

<a id="keep-the-final-reply-in-the-plan"></a>

### Keep the final reply in the plan

Suppose you ask your agent to fix a failed import and tell QA which sample to rerun. It might save the sample number in its research notes and still leave it out of the handoff.

In the main English skill, the Codex plugin and Pi, the agent now drafts the requested details in the selected `task_plan.md` as soon as you ask.

```markdown
## Final reply
Ask QA to rerun sample FC-218 with the updated importer.
```

If you change the sample, the agent updates that line. Before replying, it checks the draft against your latest instructions and reports the actual test result, even if the check failed. Keep secrets out of the plan.

For one saved outcome, use `init-session.sh --quick "Task name"` or `init-session.ps1 -Quick "Task name"`. Both create one phase, an acceptance check and a next step. For work with dependencies or several handoffs, omit the quick flag.

[Track a goal and verify outcomes](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/skills/planning-with-files/verification.md) when a task needs to survive a handoff. The owner records the original request once and adds confirmed corrections in order. A newer rule changes only the affected outcome. Other constraints remain active.

For example, “round each line before summing” changes how to verify totals. It leaves “keep this report private” in force. A green test of the old rounding rule cannot verify the new one. Add a case where the two calculations differ.

For consequential work, choose a case that exercises two rules together before coding. Predict the exact result from the request. Compare both the test and the output with it. A green test can share the implementation's mistake.

The optional [independent check](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/skills/planning-with-files/verification.md#independent-checks-from-the-start) uses a separate required outcome from the start. Pass `guard --independent ID` to require fresh evidence for the entire accepted scope. The host selects the check. It can run locally without another agent. Pass `--unresolved` on each review while a scope decision remains open.

Use `verify-plan.py brief` to read the saved goal, `status` to inspect checks and `guard` to compare evidence with the independently confirmed scope. Only `check` runs an explicitly supplied command. The guard can recommend a bounded repair or recheck. An explicit stop, exhausted budget or stalled attempt calls for a handoff. See [optional Stop reminders](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/tracked-stop.md) for Claude Code and Codex.

Try the [handoff exercise](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/examples/check-handoff/README.md). A completed phase records progress. To establish that the current artifact passes, check the evidence for that version. The [experimental Linux profile](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/secure-planning/V5.md) has a separate operator-run verifier for selected GitHub Actions results.

See the [benchmarks and their limits](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/README.md#benchmark-results) for historical comparisons.

<div><a id="the-problem"></a><a id="the-solution-3-file-pattern"></a><a id="the-core-principle"></a><a id="why-this-skill"></a><a id="the-manus-principles"></a></div>

## The 3-file pattern

```
Context Window = RAM (volatile, limited)
Filesystem = Disk (persistent, unlimited)

→ Anything important gets written to disk.
```

The skill keeps your plan, findings, and progress in your project:

```
your-project/
├── task_plan.md   ← phases + checkboxes; the resume point after /clear
├── findings.md    ← research notes and decisions, appended as you go
└── progress.md    ← session log and test results
```

For parallel tasks, give each plan its own `.planning/<id>/` directory and pin each session with `PLAN_ID`. A shared `.active_plan` pointer cannot isolate concurrent sessions. Keep private plans out of version control.

The three files build on [Manus’s approach to context engineering](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus).

<a id="hermes-agent-first-class-support-cli-and-desktop"></a>

<a id="readme-nav-hosts"></a>

## First-class hosts: native plugins

> [!TIP]
> Native integrations load planning context, provide progress reminders and support a completion gate. Commands and model-callable tools depend on the host; Qoder CLI loads the skill and lifecycle hooks without the Claude-specific command prompts. The [platform setup guides](#enhanced-support-per-ide-setup-guides) describe each integration and the standard Agent Skills routes.


<details>
<summary><strong>🌐 Available in 5 other languages</strong></summary>

**🇸🇦 العربية / Arabic**
```bash
npx skills add OthmanAdi/planning-with-files --skill planning-with-files-ar -g
```

**🇩🇪 Deutsch / German**
```bash
npx skills add OthmanAdi/planning-with-files --skill planning-with-files-de -g
```

**🇪🇸 Español / Spanish**
```bash
npx skills add OthmanAdi/planning-with-files --skill planning-with-files-es -g
```

**🇨🇳 中文版 / Chinese (Simplified)**
```bash
npx skills add OthmanAdi/planning-with-files --skill planning-with-files-zh -g
```

**🇹🇼 正體中文版 / Chinese (Traditional)**
```bash
npx skills add OthmanAdi/planning-with-files --skill planning-with-files-zht -g
```

These are real translations, not an English body with a translated description: the SKILL.md prose, the templates, and the user-facing output of `check-complete`, `init-session` and `session-catchup` are all localized. Use the phase headings and status fields in your chosen template. The completion checker reads statuses from those phase blocks and skips examples and notes outside them.

Since v3.10.0 the variants also ship the full script surface: attestation, the Stop gate, the ledger, phase status and plan-doctor used to be canonical-only, which quietly made every non-English install a subset install. Full details, including what changed on the plugin route in v3.11.0, are in [docs/languages.md](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/languages.md).

They live under `skills/i18n/`, one directory deeper than the canonical skill. The install commands above are unchanged, because `npx skills add` resolves `--skill` by skill name across the whole repository. The Claude Code plugin scan reads `skills/*/SKILL.md` without recursing, so the plugin route registers the canonical skill alone and no longer carries five extra descriptions in every session's system prompt. On that route the `/plan-ar`, `/plan-de`, `/plan-es`, `/plan-zh` and `/plan-zht` commands read the translated skill from disk instead of invoking it by name.

</details>

<details id="enhanced-support-per-ide-setup-guides">
<summary><strong>🛠️ Enhanced Support: per-IDE setup guides</strong></summary>

| IDE | Installation Guide | Integration |
|-----|-------------------|-------------|
| Claude Code | [Installation](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/installation.md) | Plugin + SKILL.md + Hooks (CPython 3.6+ fast path, 3.8+ shell route) |
| Cursor | [Cursor Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/cursor.md) | Skills + [hooks.json](https://cursor.com/docs/hooks) |
| GitHub Copilot | [Copilot Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/copilot.md) | [Hooks](https://docs.github.com/en/copilot/reference/hooks-configuration) (incl. errorOccurred) |
| Mastra Code | [Mastra Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/mastra.md) | Skills + [Hooks](https://mastra.ai/docs/mastra-code/configuration) |
| Gemini CLI | [Gemini Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/gemini.md) | Skills + [Hooks](https://geminicli.com/docs/hooks/) |
| Kiro | [Kiro Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/kiro.md) | [Agent Skills](https://kiro.dev/docs/skills/) |
| Codex | [Codex Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/codex.md) | [Skills + Hooks](https://developers.openai.com/codex/skills) |
| Qoder CLI | [Installation](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/installation.md#2-qoder-plugin) | Skill + seven lifecycle hooks; Bash and Python 3.10+ required |
| Hermes Agent | [Hermes Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/hermes.md) | Skill + native plugin (tools, `/pwf`, `pre_llm_call`, `post_tool_call`, `pre_verify` gate), CLI and Desktop |
| CodeBuddy | [CodeBuddy Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/codebuddy.md) | [Skills + Hooks](https://www.codebuddy.ai/docs/cli/skills) |
| FactoryAI Droid | [Factory Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/factory.md) | [Skills + Hooks](https://docs.factory.ai/cli/configuration/skills) |
| OpenCode | [OpenCode Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/opencode.md) | Native plugin `opencode-planning-with-files` (`chat.message` injection, write reminders, compaction flush, `session.idle` gate, `pwf_*` tools, `/pwf` commands) + skill |
| DeepSeek Harness | [DeepSeek Harness Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/deepseek-harness.md) | Native plugin `dsh-planning-with-files` (`agent/pre-step` injection, write reminders, post-compaction restore, `agent/turn-stopping` gate, `pwf_*` tools, `/pwf` commands) + skill |

</details>

<details>
<summary><strong>🧭 Standard Agent Skills: discovery paths</strong></summary>

| IDE | Installation Guide | Skill Discovery Path |
|-----|-------------------|---------------------|
| Continue | [Continue Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/continue.md) | `.continue/skills/` + [.prompt files](https://docs.continue.dev/customize/deep-dives/prompts) |
| Pi Agent | [Pi Agent Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/pi-agent.md) | `.pi/skills/` ([npm package](https://www.npmjs.com/package/planning-with-files)) |
| OpenClaw | [OpenClaw Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/openclaw.md) | `.openclaw/skills/` ([docs](https://docs.openclaw.ai/tools/skills)) |
| Autohand Code | [Autohand Code Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/autohand.md) | `~/.autohand/skills/` or `.autohand/skills/` |
| AtomCode | [AtomCode Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/atomcode.md) | `~/.agents/skills/` or `.agents/skills/`. The plugin adds plan context at startup and on each prompt. AtomCode 5.3.1 ignores Stop blocks. |
| Antigravity | [Antigravity Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/antigravity.md) | `.agent/skills/` ([docs](https://codelabs.developers.google.com/getting-started-with-antigravity-skills)) |
| Kilocode | [Kilocode Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/kilocode.md) | `.kilocode/skills/` ([docs](https://kilo.ai/docs/agent-behavior/skills)) |
| AdaL CLI (Sylph AI) | [AdaL Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/adal.md) | `.adal/skills/` ([docs](https://docs.sylph.ai/features/plugins-and-skills)) |

> **Note:** If your IDE uses the legacy Rules system instead of Skills, see the [`legacy-rules-support`](https://github.com/OthmanAdi/planning-with-files/tree/legacy-rules-support) branch.

</details>

<details>
<summary><strong>📦 Sandbox runtimes</strong></summary>

| Runtime | Status | Guide | Notes |
|---------|--------|-------|-------|
| BoxLite | ✅ Documented | [BoxLite Setup](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/boxlite.md) | Run Claude Code + planning-with-files inside hardware-isolated micro-VMs |

> BoxLite is a sandbox runtime, not an IDE. Skills load via [ClaudeBox](https://github.com/boxlite-ai/claudebox), BoxLite's official Claude Code integration layer.

</details>

<a id="faq"></a>

<details>
<summary><strong>❓ FAQ</strong></summary>


### How do I stop my coding agent from losing its plan after /clear or a crash?

Save the current goal, each correction and the latest check before the session ends. Open the same project and ask the next agent to read the selected `task_plan.md`, `findings.md` and `progress.md`. Ask it to compare those notes with the actual files before making changes. Unsaved decisions can still be lost.

### Can Planning with Files prevent AI hallucinations?

No. To catch a hallucinated fix, ask for the same test failing on the original code and passing on the current version. A missing test or an interrupted run leaves the fix unverified. [See how to check two fixes separately](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/skills/planning-with-files/verification.md#check-each-requested-fix).

### What is the best way to plan a long coding task with AI?

Give each requirement a check, save one next step and update the evidence when the code changes. If you ask for a new feature halfway through, have the agent state which earlier constraints still apply. For a quick answer, stay in chat. For one saved outcome, use `--quick` or `-Quick`.

### What is the difference between planning-with-files and an agent memory tool?

An agent memory tool helps recall facts across sessions. Planning with Files tracks the current task, including its scope, decisions and open checks. You can use both together.

### How does this prevent context rot?

Context rot happens when an agent starts overlooking details in a long conversation. A short plan on disk gives the agent a way to recover the goal. Supported hooks can reload a bounded excerpt. After a handoff, read the full selected files because the excerpt may omit an earlier failure.

### Which coding agents does this work with?

Claude Code, OpenAI Codex CLI, Cursor, GitHub Copilot, Kiro, OpenCode, Continue, Pi, Hermes Agent, CodeBuddy, Factory, Mastra, and 70+ others via the SKILL.md open standard (the `npx skills` installer alone targets 71 agents). Since v3.7.0 the repo also ships the cross-tool `.agents/skills/planning-with-files/` layout in-tree, so tools that read the Agent Skills standard path natively (Zed, Amp, Warp, Devin, Antigravity, Gemini CLI, Cursor) discover the current skill from a plain `git clone` with no per-tool setup. Installation is one command; see [Quick Install](#quick-install) above.

### How does this work with Claude Code's plan mode?

Use Claude Code’s plan mode to agree on the approach. Then ask the agent to record the approved phases in the selected `task_plan.md`. PWF tracks changes and results as you work. Active hooks can bring the plan back into context.

### What happens to the plan files after a task is complete?

The initializer preserves existing files. Start a named plan for a new task. Archive a finished named plan only when you choose to. Preview with `set-active-plan.sh --archive <slug>` or `--restore <slug>` and apply with `--yes`. Legacy root plans cannot be archived. See the [plan lifecycle](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/workflow.md#after-completion-what-happens-to-the-plan-files).

### How fast are the hooks?

The v3.6.0 measurement was 289 ms for one hook invocation. Timing depends on the host, shell and project. Check your own install with [the planning doctor](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/docs/installation.md).

</details>

<a id="community"></a>

<details>
<summary><strong>🚀 Explore projects built with Planning with Files →</strong></summary>

### Forks & Extensions

| Fork | Author | What They Built |
|------|--------|-----------------|
| [devis](https://github.com/st01cs/devis) | [@st01cs](https://github.com/st01cs) | Interview-first workflow, `/devis:intv` and `/devis:impl` commands, guaranteed activation |
| [multi-manus-planning](https://github.com/kmichels/multi-manus-planning) | [@kmichels](https://github.com/kmichels) | Multi-project support, SessionStart git sync |
| [plan-cascade](https://github.com/Taoidle/plan-cascade) | [@Taoidle](https://github.com/Taoidle) | Multi-level task orchestration, parallel execution, multi-agent collaboration |
| [agentfund-skill](https://github.com/RioTheGreat-ai/agentfund-skill) | [@RioTheGreat-ai](https://github.com/RioTheGreat-ai) | Crowdfunding for AI agents with milestone-based escrow on Base |
| [openclaw-github-repo-commander](https://github.com/wd041216-bit/openclaw-github-repo-commander) | [@wd041216-bit](https://github.com/wd041216-bit) | 7-stage GitHub repo audit, optimization, and cleanup workflow for OpenClaw |
| [planning-with-sysspec](https://github.com/tianshan/planning-with-sysspec) | [@tianshan](https://github.com/tianshan) | Spec-first extension adding structured module specifications, spec deltas and validation matrices ([source](https://github.com/tianshan/planning-with-sysspec/blob/66ff12e1e9e06e3303e54f2b5f94780d9e81a357/README.md#L188-L194)) |
| [pwf-interview](https://github.com/lutaria/pwf-interview) | [@lutaria](https://github.com/lutaria) | Resume a Codex requirements or design interview at the next open question in the same PWF plan ([source](https://github.com/lutaria/pwf-interview/blob/94dab072b18827e5e3690c071228fdda1cd7c8eb/README.md#how-a-saved-interview-works)) |

### Used in the Wild

| Project | What It Is |
|---------|-----------|
| [lincolnwan/Planning-with-files-copilot-agent](https://github.com/lincolnwan/Planning-with-files-copilot-agent) | Entire Copilot agent repo built around the planning-with-files skill |
| [cooragent/ClarityFinance](https://github.com/cooragent/ClarityFinance) | AI finance agent framework, Planning-with-Files approach directly credited |
| [oeftimie/vv-claude-harness](https://github.com/oeftimie/vv-claude-harness) | Claude Code harness built on Manus-style persistent markdown planning |
| [jessepwj/CCteam-creator](https://github.com/jessepwj/CCteam-creator) | Multi-agent team orchestration skill using file-based planning |
| [smallnest/langgraphgo: Manus Agent](https://github.com/smallnest/langgraphgo/tree/master/examples/manus_agent) | Go implementation of the planning-with-files pattern with persistent task plans, research notes and output files ([source](https://github.com/smallnest/langgraphgo/blob/8babee09de0efb8762310f3bf6ad57070abddeb6/examples/manus_agent/README.md#L14-L37)) |
| [a5c-ai/babysitter](https://github.com/a5c-ai/babysitter) | SDK planning, execution, session-recovery and verification processes adapted from planning-with-files ([source](https://github.com/a5c-ai/babysitter/blob/feb68abe397acc14f32b34984975c48fedba2b33/library/methodologies/planning-with-files/README.md#L1-L29)) |

### Skill Registries & Hubs

| Registry | What It Is |
|----------|-----------|
| [buzhangsan/skill-manager](https://github.com/buzhangsan/skill-manager) | Bilingual (EN/中文) Claude Code skill hub; planning-with-files installable one-click |

### Bundled snapshots & adaptations

| Project | Verified relationship |
|---------|-----------------------|
| [benchflow-ai/skillsbench](https://github.com/benchflow-ai/skillsbench) | Bundles planning-with-files v2.1.2 in its organize-messy-files benchmark task ([snapshot](https://github.com/benchflow-ai/skillsbench/blob/f860ecf02ef53412a030f8661c83d644b739ff01/tasks/organize-messy-files/environment/skills/planning-with-files/SKILL.md)) |
| [sickn33/agentic-awesome-skills](https://github.com/sickn33/agentic-awesome-skills) | Cross-agent skill collection shipping an adapted planning-with-files copy, originally imported at v2.1.2 ([import](https://github.com/sickn33/agentic-awesome-skills/blob/7f46ed8ca119949ad3b406bc85e727db84ee6ece/skills/planning-with-files/SKILL.md)) |

*Built something? [Open an issue](https://github.com/OthmanAdi/planning-with-files/issues) to get listed!*

Full list of everyone who made this project better: [CONTRIBUTORS.md](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/./CONTRIBUTORS.md).

</details>

[Release history](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/CHANGELOG.md) · [Full guide](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/README.md#full-reference) · [Commands](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/README.md#commands) · [Contributing](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/CONTRIBUTING.md) · [MIT license](https://github.com/OthmanAdi/planning-with-files/blob/v3.37.5/LICENSE)


## Star History

<a href="https://repostars.dev/?repos=OthmanAdi%2Fplanning-with-files&amp;theme=aurora"><img src="https://wsrv.nl/?url=https%3A%2F%2Frepostars.dev%2Fapi%2Fog%3Frepos%3DOthmanAdi%252Fplanning-with-files%26theme%3Daurora&amp;cy=228&amp;ch=334&amp;maxage=1d" width="100%" alt="Star History Chart" /></a>

## ClawHub Downloads

<a href="https://skill-history.com/othmanadi/planning-with-files"><img src="https://skill-history.com/chart/othmanadi/planning-with-files.svg" width="100%" alt="ClawHub Download History Chart" /></a>
