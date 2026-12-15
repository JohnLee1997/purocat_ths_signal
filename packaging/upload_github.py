# -*- coding: utf-8 -*-
"""把仓库传上 GitHub，顺手发一个带安装包的 Release。用法：

    python packaging/upload_github.py                    # 不带参数就是传到 DEFAULT_REPO
    python packaging/upload_github.py --tag v1.0         # 顺便打 tag、发 Release（见下）
    python packaging/upload_github.py --check            # 只检查，不真传
    python packaging/upload_github.py 别的仓库地址.git     # 偶尔传别的仓库才需要带地址

上传哪些文件、怎么配令牌，详细说明见同目录的「发布到GitHub.md」。

地址：https://github.com/JohnLee1997/purocat_ths_signal

它做四件事：

1. 检查 git 身份不是占位的（thsPrj <thsprj@local> 是当初 git init 用的占位，传之前要换成你自己的，
   见提示）；工作区是干净的（都提交过了）。
2. 把 origin 指到你的仓库，push 当前分支（master）。
3. 发 Release：需要环境变量里有 GITHUB_TOKEN（或 GH_TOKEN）——GitHub 网页上 Settings → Developer
   settings → Personal access tokens 生成一个有 repo 权限的令牌，然后
   `set GITHUB_TOKEN=ghp_xxx`（cmd）或 `$env:GITHUB_TOKEN="ghp_xxx"`（PowerShell）再跑本脚本。
   有令牌：自动建 tag、写发布说明、把 packaging\\KuroCat股票版-安装包.exe 传成附件。
   没令牌：跳过并打印手动发布的网页地址（浏览器里点一下也很快）。
4. 传完打印仓库和 Release 的网址。

不想现在发 Release 就不带 --tag 跑，以后随时补：python packaging/upload_github.py <仓库地址> --tag v1.0
"""
import argparse
import hashlib
import json
import os
import subprocess
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
INSTALLER = os.path.join(HERE, "KuroCat股票版-安装包.exe")
PLACEHOLDER = ("thsPrj", "thsprj@local")      # git init 时用的占位身份
DEFAULT_REPO = "https://github.com/JohnLee1997/purocat_ths_signal.git"


def git(*args, **kw):
    out = subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    if out.returncode != 0:
        raise SystemExit("git %s 失败：\n%s" % (" ".join(args[:2]), (out.stderr or out.stdout).strip()[:800]))
    return (out.stdout or "").strip()


def normalize(url):
    if ":" not in url and "/" in url:                       # owner/name 的简写
        url = "https://github.com/%s.git" % url
    if not url.endswith(".git"):
        url += ".git"
    if not url.startswith("https://github.com/"):
        raise SystemExit("看不懂这个仓库地址：%s\n要 https://github.com/用户名/仓库名.git 这样的" % url)
    return url


def owner_repo(url):
    tail = url.split("github.com/", 1)[1][:-4]              # 去掉 .git
    owner, _, name = tail.partition("/")
    if not owner or not name:
        raise SystemExit("仓库地址里读不出 用户名/仓库名：%s" % url)
    return owner, name


def api(token, path, payload=None, expect=200, raw=None, content_type="application/json"):
    req = urllib.request.Request("https://api.github.com" + path,
                                 data=(json.dumps(payload).encode() if payload is not None else raw),
                                 headers={"Authorization": "token " + token, "Accept": "application/vnd.github+json",
                                          "Content-Type": content_type, "User-Agent": "thsPrj-uploader"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=120) as r:
        body = r.read()
        if r.status != expect:
            raise SystemExit("GitHub 接口 %s 返回 %d" % (path, r.status))
        return json.loads(body) if body else {}


def main():
    parser = argparse.ArgumentParser(description="把仓库传上 GitHub（详见文件开头的说明）")
    parser.add_argument("repo", nargs="?", default=DEFAULT_REPO,
                        help="仓库地址，https://github.com/用户名/仓库名.git（或简写 用户名/仓库名）；不带就是 " + DEFAULT_REPO)
    parser.add_argument("--tag", help="发一个这个 tag 的 Release，并把安装包传成附件")
    parser.add_argument("--draft", action="store_true", help="Release 先存成草稿，检查过再在网页上发布")
    parser.add_argument("--notes", help="发布说明（不写就用默认的一份）")
    parser.add_argument("--check", action="store_true", help="只检查，不真传")
    args = parser.parse_args()

    url = normalize(args.repo)
    owner, name = owner_repo(url)
    print("仓库：%s/%s" % (owner, name))

    # 1. 身份和工作区
    user = git("config", "user.name")
    mail = git("config", "user.email")
    if (user, mail) == PLACEHOLDER or "thsprj@local" in mail:
        raise SystemExit("git 身份还是占位的（%s <%s>），先换成你自己的再传：\n"
                         '  git config user.name "你的名字"\n'
                         '  git config user.email "你的邮箱"\n'
                         "  git commit --amend --reset-author --no-edit   # 把上一条提交的作者也改过来" % (user, mail))
    print("身份：%s <%s>" % (user, mail))
    dirty = git("status", "--porcelain")
    if dirty:
        raise SystemExit("工作区还有没提交的东西，先提交干净再传：\n" + dirty[:600])
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    print("分支：%s，最新提交：%s" % (branch, git("log", "-1", "--format=%h %s")))

    # 2. 远程和推送
    remotes = git("remote", "get-url", "origin") if subprocess.run(["git", "remote"], cwd=ROOT, capture_output=True, text=True).stdout.split() else ""
    if remotes:
        if remotes != url:
            git("remote", "set-url", "origin", url)
            print("origin 从 %s 改到 %s" % (remotes, url))
    else:
        git("remote", "add", "origin", url)
        print("加了 origin")
    if args.check:
        print("检查完了，没传（--check）。要传就去掉 --tag/--check 再跑一回。")
        return
    print("推送 %s …（第一次可能要你登录一次 GitHub）" % branch)
    push = subprocess.run(["git", "push", "-u", "origin", branch], cwd=ROOT)
    if push.returncode != 0:
        raise SystemExit("push 没成功（上面是 git 的原话）。多半是网络到不了 github.com：这台机器的代理在"
                         " 127.0.0.1:7897，git 已经配置成访问 github.com 时走它——看看代理软件开没开、端口对不对"
                         "（git config --global --get http.https://github.com.proxy）。")
    print("推上去了：https://github.com/%s/%s" % (owner, name))

    # 3. Release（可选）
    if not args.tag:
        print("没带 --tag，不发 Release。以后想发：python packaging/upload_github.py %s --tag v1.0" % args.repo)
        return
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        print("环境变量里没有 GITHUB_TOKEN，自动发布跳过。手动发也很快：")
        print("  1. 浏览器打开 https://github.com/%s/%s/releases/new" % (owner, name))
        print("  2. tag 选/填 %s，标题写个版本号" % args.tag)
        print("  3. 把 %s 拖进附件，发布" % os.path.basename(INSTALLER))
        return
    if not os.path.isfile(INSTALLER):
        raise SystemExit("找不到安装包：%s\n先跑 python packaging/build_installer.py" % INSTALLER)
    size = os.path.getsize(INSTALLER)
    sha = hashlib.sha256(open(INSTALLER, "rb").read()).hexdigest()[:16]
    notes = args.notes or ("KuroCat股票版 %s\n\n- Windows 安装包，约 %.0f MB，按当前用户安装，不需要管理员权限\n"
                           "- 全新安装不预置任何信号：自选、指标、规则都由你自己填\n"
                           "- 也可以从源码跑：pip install -r requirements.txt && python pet.py\n\n"
                           "（安装包 SHA-256 前 16 位：%s）" % (args.tag, size / 1e6, sha))
    print("建 Release %s …" % args.tag)
    rel = api(token, "/repos/%s/%s/releases" % (owner, name),
              {"tag_name": args.tag, "target_commitish": branch, "name": "KuroCat股票版 " + args.tag,
               "body": notes, "draft": args.draft})
    with open(INSTALLER, "rb") as f:
        api(token, "/repos/%s/%s/releases/%s/assets?name=%s" % (owner, name, rel["id"],
             urllib.parse.quote("KuroCat股票版-安装包.exe")), raw=f.read(), content_type="application/octet-stream")
    print("安装包传好了（%.0f MB）。Release：%s" % (size / 1e6, rel["html_url"]))


if __name__ == "__main__":
    main()
