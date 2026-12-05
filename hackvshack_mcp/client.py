from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from .bypass import CloudflareBypassSession


class HackVsHackClient:
    baseUrl = "https://hackvshack.net"

    def __init__(
        self,
        cookieFile: Optional[str] = None,
        proxy: Optional[str] = None,
        downloadDir: Optional[str] = None,
    ) -> None:
        self.http = CloudflareBypassSession(
            baseUrl=self.baseUrl,
            cookieFile=cookieFile,
            proxy=proxy,
        )
        self.downloadDir = Path(
            downloadDir or os.getenv("HACKVSHACK_DOWNLOAD_DIR") or (Path.cwd() / "downloads")
        )
        self.csrfToken: Optional[str] = None

    def soup(self, html: str) -> BeautifulSoup:
        return BeautifulSoup(html, "html.parser")

    def extractPageMeta(self, sp: BeautifulSoup) -> dict[str, Any]:
        htmlTag = sp.find("html")
        csrf = htmlTag.get("data-csrf") if isinstance(htmlTag, Tag) else None
        if csrf:
            self.csrfToken = str(csrf)
        loggedIn = htmlTag.get("data-logged-in") == "true" if isinstance(htmlTag, Tag) else False
        userLink = sp.select_one(".p-navgroup-link--user .p-navgroup-linkText")
        return {
            "loggedIn": loggedIn,
            "username": userLink.get_text(strip=True) if userLink else None,
            "csrf": self.csrfToken,
            "title": sp.title.get_text(strip=True) if sp.title else None,
        }

    def getCsrf(self, path: str = "/") -> str:
        if self.csrfToken:
            return self.csrfToken
        resp = self.http.get(path)
        sp = self.soup(resp.text)
        meta = self.extractPageMeta(sp)
        if not meta["csrf"]:
            inp = sp.find("input", {"name": "_xfToken"})
            if inp and inp.get("value"):
                self.csrfToken = str(inp["value"])
        if not self.csrfToken:
            raise RuntimeError("Could not obtain XenForo _xfToken CSRF token.")
        return self.csrfToken

    def absUrl(self, href: Optional[str]) -> Optional[str]:
        if not href:
            return None
        return urljoin(self.baseUrl + "/", href)

    def extractError(self, sp: BeautifulSoup) -> Optional[str]:
        err = sp.select_one(".blockMessage--error, .blockMessage--important, .formInfo--error")
        if err:
            return err.get_text(" ", strip=True)
        return None

    def extractPagination(self, sp: BeautifulSoup) -> dict[str, Any]:
        current = sp.select_one(".pageNav-page--current a")
        pages = [a.get_text(strip=True) for a in sp.select(".pageNav-page a")]
        lastPage = 1
        for p in pages:
            if p.isdigit():
                lastPage = max(lastPage, int(p))
        return {
            "currentPage": int(current.get_text(strip=True)) if current and current.get_text(strip=True).isdigit() else 1,
            "totalPages": lastPage,
        }

    def parseThreadItems(self, sp: BeautifulSoup) -> list[dict[str, Any]]:
        threads: list[dict[str, Any]] = []
        for item in sp.select(".structItem--thread"):
            titleLinks = item.select(".structItem-title a")
            titleA = None
            prefix = None
            for a in titleLinks:
                href = a.get("href", "")
                if "/threads/" in href:
                    titleA = a
                elif "prefix_id=" in href:
                    prefix = a.get_text(strip=True)
            if not titleA and titleLinks:
                titleA = titleLinks[-1]

            authorEl = item.select_one(".structItem-minor .username")
            timeEl = item.select_one(".structItem-startDate time")
            repliesEl = item.select_one(".structItem-cell--meta dl:nth-of-type(1) dd")
            viewsEl = item.select_one(".structItem-cell--meta dl:nth-of-type(2) dd")
            href = titleA.get("href") if titleA else None
            tidMatch = re.search(r"/threads/(?:[^/]+\.)?(\d+)/", href or "")

            threads.append(
                {
                    "threadId": int(tidMatch.group(1)) if tidMatch else None,
                    "title": titleA.get_text(strip=True) if titleA else "",
                    "prefix": prefix,
                    "url": self.absUrl(href),
                    "author": authorEl.get_text(strip=True) if authorEl else item.get("data-author"),
                    "createdAt": timeEl.get("datetime") if timeEl else None,
                    "replies": repliesEl.get_text(strip=True) if repliesEl else None,
                    "views": viewsEl.get_text(strip=True) if viewsEl else None,
                }
            )
        return threads

    def getSessionStatus(self) -> dict[str, Any]:
        resp = self.http.get("/")
        sp = self.soup(resp.text)
        meta = self.extractPageMeta(sp)
        meta["statusCode"] = resp.status_code
        meta["cookieFile"] = str(self.http.cookieFile)
        return meta

    def login(
        self,
        usernameOrEmail: str,
        password: str,
        remember: bool = True,
        twofaCode: Optional[str] = None,
    ) -> dict[str, Any]:
        resp = self.http.get("/login/")
        sp = self.soup(resp.text)
        meta = self.extractPageMeta(sp)
        if meta["loggedIn"]:
            return {"ok": True, "alreadyLoggedIn": True, "username": meta["username"]}

        tokenInp = sp.select_one('form[action="/login/login"] input[name="_xfToken"]')
        xfToken = tokenInp["value"] if tokenInp and tokenInp.get("value") else self.getCsrf("/login/")

        data: dict[str, Any] = {
            "_xfToken": xfToken,
            "login": usernameOrEmail,
            "password": password,
            "remember": "1" if remember else "0",
            "_xfRedirect": f"{self.baseUrl}/",
        }
        loginResp = self.http.post(
            "/login/login",
            data=data,
            headers={"Referer": f"{self.baseUrl}/login/"},
            allow_redirects=True,
        )
        postSoup = self.soup(loginResp.text)
        postMeta = self.extractPageMeta(postSoup)

        if not postMeta["loggedIn"] and "/login/two-step" in loginResp.url:
            if not twofaCode:
                return {
                    "ok": False,
                    "requires2fa": True,
                    "message": "2FA code required. Call login again with twofaCode.",
                    "url": loginResp.url,
                }
            tfaTokenInp = postSoup.select_one('input[name="_xfToken"]')
            providerInp = postSoup.select_one('input[name="provider"]')
            tfaResp = self.http.post(
                loginResp.url,
                data={
                    "_xfToken": tfaTokenInp["value"] if tfaTokenInp else xfToken,
                    "code": twofaCode,
                    "provider": providerInp["value"] if providerInp else "totp",
                    "remember": "1" if remember else "0",
                    "_xfRedirect": f"{self.baseUrl}/",
                },
                allow_redirects=True,
            )
            postSoup = self.soup(tfaResp.text)
            postMeta = self.extractPageMeta(postSoup)

        if postMeta["loggedIn"]:
            self.http.saveCookies()
            return {"ok": True, "username": postMeta["username"], "url": loginResp.url}

        err = self.extractError(postSoup) or "Login failed (invalid credentials or captcha required)."
        return {"ok": False, "error": err, "statusCode": loginResp.status_code, "url": loginResp.url}

    def logout(self) -> dict[str, Any]:
        resp = self.http.get("/")
        sp = self.soup(resp.text)
        meta = self.extractPageMeta(sp)
        if not meta["loggedIn"]:
            self.http.clearCookies()
            return {"ok": True, "message": "Already logged out; local cookies cleared."}
        logoutA = sp.select_one('a[href*="/logout/"]')
        if logoutA and logoutA.get("href"):
            self.http.get(logoutA["href"], allow_redirects=True)
        self.http.clearCookies()
        self.csrfToken = None
        return {"ok": True, "message": "Logged out and cleared cookies."}

    def inspectRegisterForm(self) -> dict[str, Any]:
        resp = self.http.get("/register/")
        sp = self.soup(resp.text)
        form = sp.select_one('form[action="/register/register"]')
        if not form:
            return {"ok": False, "error": "Registration form not found", "statusCode": resp.status_code}

        hiddenFields: dict[str, str] = {}
        for inp in form.select('input[type="hidden"]'):
            name = inp.get("name")
            if name:
                hiddenFields[name] = inp.get("value", "")

        fieldMap: dict[str, str] = {}
        for inp in form.select("input"):
            ac = inp.get("autocomplete")
            name = inp.get("name")
            if not name:
                continue
            if ac == "username":
                fieldMap["username"] = name
            elif ac == "email":
                fieldMap["email"] = name
            elif ac == "new-password":
                fieldMap["password"] = name

        captchaEl = form.select_one('[data-xf-init="h-captcha"], .h-captcha')
        sitekey = captchaEl.get("data-sitekey") if captchaEl else None

        return {
            "ok": True,
            "action": self.absUrl(form.get("action")),
            "fieldMap": fieldMap,
            "hiddenFields": hiddenFields,
            "captcha": {
                "type": "hcaptcha" if sitekey else None,
                "sitekey": sitekey,
                "pageUrl": f"{self.baseUrl}/register/",
            },
        }

    def register(
        self,
        username: str,
        email: str,
        password: str,
        hcaptchaToken: Optional[str] = None,
        captchaApiKey: Optional[str] = None,
        captchaProvider: str = "2captcha",
    ) -> dict[str, Any]:
        formInfo = self.inspectRegisterForm()
        if not formInfo.get("ok"):
            return formInfo

        sitekey = formInfo["captcha"]["sitekey"]
        if sitekey and not hcaptchaToken:
            apiKey = captchaApiKey or os.getenv("CAPTCHA_API_KEY")
            if apiKey:
                hcaptchaToken = self.solveHcaptcha(
                    sitekey=sitekey,
                    pageUrl=formInfo["captcha"]["pageUrl"],
                    apiKey=apiKey,
                    provider=captchaProvider,
                )
            else:
                return {
                    "ok": False,
                    "requiresCaptcha": True,
                    "captcha": formInfo["captcha"],
                    "message": (
                        "hCaptcha token required to complete registration. "
                        "Provide hcaptchaToken or set CAPTCHA_API_KEY (2captcha/capsolver)."
                    ),
                }

        fmap = formInfo["fieldMap"]
        payload: dict[str, Any] = dict(formInfo["hiddenFields"])
        payload[fmap.get("username", "username")] = username
        payload[fmap.get("email", "email")] = email
        payload[fmap.get("password", "password")] = password
        payload["accept"] = "1"
        if hcaptchaToken:
            payload["h-captcha-response"] = hcaptchaToken
            payload["g-recaptcha-response"] = hcaptchaToken

        resp = self.http.post(
            "/register/register",
            data=payload,
            headers={"Referer": f"{self.baseUrl}/register/"},
            allow_redirects=True,
        )
        sp = self.soup(resp.text)
        meta = self.extractPageMeta(sp)
        err = self.extractError(sp)
        if meta["loggedIn"] and not err:
            self.http.saveCookies()
            return {"ok": True, "username": meta["username"], "url": resp.url}
        return {
            "ok": False,
            "error": err or "Registration did not complete; check response details.",
            "statusCode": resp.status_code,
            "url": resp.url,
        }

    def solveHcaptcha(self, sitekey: str, pageUrl: str, apiKey: str, provider: str = "2captcha") -> str:
        if provider == "capsolver":
            create = self.http.session.post(
                "https://api.capsolver.com/createTask",
                json={
                    "clientKey": apiKey,
                    "task": {"type": "HCaptchaTaskProxyLess", "websiteURL": pageUrl, "websiteKey": sitekey},
                },
                timeout=20,
            ).json()
            taskId = create.get("taskId")
            if not taskId:
                raise RuntimeError(f"CapSolver error: {create}")
            for _ in range(40):
                time.sleep(3)
                res = self.http.session.post(
                    "https://api.capsolver.com/getTaskResult",
                    json={"clientKey": apiKey, "taskId": taskId},
                    timeout=20,
                ).json()
                if res.get("status") == "ready":
                    return res["solution"]["gRecaptchaResponse"]
                if res.get("errorId"):
                    raise RuntimeError(f"CapSolver failed: {res}")
            raise TimeoutError("CapSolver hCaptcha timed out")

        sub = self.http.session.post(
            "https://2captcha.com/in.php",
            data={"key": apiKey, "method": "hcaptcha", "sitekey": sitekey, "pageurl": pageUrl, "json": 1},
            timeout=20,
        ).json()
        if sub.get("status") != 1:
            raise RuntimeError(f"2captcha error: {sub}")
        reqId = sub["request"]
        for _ in range(40):
            time.sleep(4)
            res = self.http.session.get(
                "https://2captcha.com/res.php",
                params={"key": apiKey, "action": "get", "id": reqId, "json": 1},
                timeout=20,
            ).json()
            if res.get("status") == 1:
                return res["request"]
            if res.get("request") != "CAPCHA_NOT_READY":
                raise RuntimeError(f"2captcha failed: {res}")
        raise TimeoutError("2captcha hCaptcha timed out")

    def listForums(self) -> dict[str, Any]:
        resp = self.http.get("/")
        sp = self.soup(resp.text)
        meta = self.extractPageMeta(sp)
        categories: list[dict[str, Any]] = []

        for catBlock in sp.select(".block--category"):
            catTitleEl = catBlock.select_one(".block-header a")
            forums: list[dict[str, Any]] = []
            for node in catBlock.select(".node--forum"):
                titleEl = node.select_one(".node-title a")
                if not titleEl:
                    continue
                href = titleEl.get("href", "")
                fidM = re.search(r"/forums/(?:[^/]+\.)?(\d+)/", href)
                descEl = node.select_one(".node-description")
                stats = [dd.get_text(strip=True) for dd in node.select(".node-stats dd")]
                subforums = [
                    {
                        "name": sf.get_text(strip=True),
                        "url": self.absUrl(sf.get("href")),
                        "forumId": int(m.group(1)) if (m := re.search(r"/forums/(?:[^/]+\.)?(\d+)/", sf.get("href", ""))) else None,
                    }
                    for sf in node.select(".node-subNodeFlatList a")
                ]
                forums.append(
                    {
                        "forumId": int(fidM.group(1)) if fidM else None,
                        "name": titleEl.get_text(strip=True),
                        "url": self.absUrl(href),
                        "description": descEl.get_text(strip=True) if descEl else None,
                        "threadsCount": stats[0] if len(stats) > 0 else None,
                        "messagesCount": stats[1] if len(stats) > 1 else None,
                        "subforums": subforums,
                    }
                )
            categories.append(
                {
                    "category": catTitleEl.get_text(strip=True) if catTitleEl else "Uncategorized",
                    "url": self.absUrl(catTitleEl.get("href")) if catTitleEl else None,
                    "forums": forums,
                }
            )
        return {"meta": meta, "categories": categories}

    def getForum(self, forumIdOrUrl: str | int, page: int = 1) -> dict[str, Any]:
        if isinstance(forumIdOrUrl, int) or str(forumIdOrUrl).isdigit():
            base = f"/forums/{forumIdOrUrl}/"
        else:
            base = str(forumIdOrUrl)
        url = f"{base}page-{page}" if page > 1 else base
        resp = self.http.get(url)
        sp = self.soup(resp.text)
        meta = self.extractPageMeta(sp)

        h1 = sp.select_one("h1.p-title-value")
        subforums = []
        for node in sp.select(".node--forum"):
            a = node.select_one(".node-title a")
            if a:
                fidM = re.search(r"/forums/(?:[^/]+\.)?(\d+)/", a.get("href", ""))
                subforums.append(
                    {
                        "forumId": int(fidM.group(1)) if fidM else None,
                        "name": a.get_text(strip=True),
                        "url": self.absUrl(a.get("href")),
                    }
                )

        return {
            "meta": meta,
            "forumTitle": h1.get_text(strip=True) if h1 else None,
            "url": resp.url,
            "pagination": self.extractPagination(sp),
            "subforums": subforums,
            "threads": self.parseThreadItems(sp),
        }

    def getWhatsNew(self, section: str = "posts", page: int = 1) -> dict[str, Any]:
        pathMap = {
            "all": "/whats-new/",
            "posts": "/whats-new/posts/",
            "resources": "/whats-new/resources/",
            "profile-posts": "/whats-new/profile-posts/",
        }
        base = pathMap.get(section, "/whats-new/posts/")
        url = f"{base}page-{page}" if page > 1 else base
        resp = self.http.get(url)
        sp = self.soup(resp.text)
        return {
            "meta": self.extractPageMeta(sp),
            "url": resp.url,
            "pagination": self.extractPagination(sp),
            "threads": self.parseThreadItems(sp),
        }

    def getThread(self, threadIdOrUrl: str | int, page: int = 1) -> dict[str, Any]:
        if isinstance(threadIdOrUrl, int) or str(threadIdOrUrl).isdigit():
            base = f"/threads/{threadIdOrUrl}/"
        else:
            base = str(threadIdOrUrl)
        url = f"{base}page-{page}" if page > 1 else base
        resp = self.http.get(url)
        sp = self.soup(resp.text)
        meta = self.extractPageMeta(sp)

        h1 = sp.select_one("h1.p-title-value")
        breadcrumbs = []
        seenBc = set()
        for a in sp.select(".p-breadcrumbs li a"):
            txt = a.get_text(strip=True)
            if txt and txt not in seenBc:
                seenBc.add(txt)
                breadcrumbs.append({"name": txt, "url": self.absUrl(a.get("href"))})

        posts: list[dict[str, Any]] = []
        for article in sp.select("article.message"):
            postId = article.get("data-content")
            author = article.get("data-author")
            timeEl = article.select_one("time.u-dt")
            bodyEl = article.select_one(".message-body .bbWrapper")

            attachments = []
            for att in article.select(".attachmentList .attachment"):
                aLink = att.select_one("a[href*='/attachments/']")
                nameEl = att.select_one(".attachment-name")
                sizeEl = att.select(".attachment-details span")
                if aLink:
                    href = aLink.get("href", "")
                    attIdM = re.search(r"/attachments/(?:[^/]+\.)?(\d+)/", href)
                    attachments.append(
                        {
                            "attachmentId": int(attIdM.group(1)) if attIdM else None,
                            "name": (nameEl.get_text(strip=True) if nameEl else aLink.get_text(strip=True)),
                            "url": self.absUrl(href),
                            "details": [s.get_text(strip=True) for s in sizeEl],
                        }
                    )

            links = []
            if bodyEl:
                for a in bodyEl.select("a[href]"):
                    href = a.get("href", "")
                    if href.startswith("http"):
                        links.append({"text": a.get_text(strip=True), "url": href})

            posts.append(
                {
                    "postId": postId,
                    "author": author,
                    "postedAt": timeEl.get("datetime") if timeEl else None,
                    "content": bodyEl.get_text("\n", strip=True) if bodyEl else "",
                    "attachments": attachments,
                    "externalLinks": links[:30],
                }
            )

        return {
            "meta": meta,
            "title": h1.get_text(strip=True) if h1 else None,
            "url": resp.url,
            "breadcrumbs": breadcrumbs,
            "pagination": self.extractPagination(sp),
            "posts": posts,
        }

    def listResources(self, page: int = 1, categoryId: Optional[int] = None) -> dict[str, Any]:
        base = f"/black-market/categories/{categoryId}/" if categoryId else "/resources/"
        url = f"{base}page-{page}" if page > 1 else base
        resp = self.http.get(url)
        sp = self.soup(resp.text)
        resources: list[dict[str, Any]] = []
        for item in sp.select(".structItem--resource"):
            titleLinks = item.select(".structItem-title a")
            titleA = None
            prefix = None
            for a in titleLinks:
                href = a.get("href", "")
                if ("/resources/" in href or "/black-market/" in href) and "prefix_id=" not in href:
                    titleA = a
                elif "prefix_id=" in href:
                    prefix = a.get_text(strip=True)
            href = titleA.get("href") if titleA else None
            ridM = re.search(r"/(?:resources|black-market)/(?:[^/]+\.)?(\d+)/", href or "")
            authorEl = item.select_one(".structItem-minor .username")
            taglineEl = item.select_one(".structItem-resourceTagLine")
            resources.append(
                {
                    "resourceId": int(ridM.group(1)) if ridM else None,
                    "title": titleA.get_text(strip=True) if titleA else "",
                    "prefix": prefix,
                    "tagline": taglineEl.get_text(strip=True) if taglineEl else None,
                    "url": self.absUrl(href),
                    "author": authorEl.get_text(strip=True) if authorEl else None,
                }
            )
        return {
            "meta": self.extractPageMeta(sp),
            "url": resp.url,
            "pagination": self.extractPagination(sp),
            "resources": resources,
        }

    def getResource(self, resourceIdOrUrl: str | int) -> dict[str, Any]:
        url = f"/resources/{resourceIdOrUrl}/" if str(resourceIdOrUrl).isdigit() else str(resourceIdOrUrl)
        resp = self.http.get(url)
        sp = self.soup(resp.text)
        meta = self.extractPageMeta(sp)
        h1 = sp.select_one("h1.p-title-value")
        bodyEl = sp.select_one(".resourceBody .bbWrapper")
        dlBtn = sp.select_one('a[href*="/download"]')
        threadBtn = sp.select_one('a[href*="/threads/"]')
        vtLink = sp.select_one('a[href*="virustotal.com"]')
        return {
            "meta": meta,
            "title": h1.get_text(strip=True) if h1 else None,
            "url": resp.url,
            "description": bodyEl.get_text("\n", strip=True) if bodyEl else "",
            "downloadUrl": self.absUrl(dlBtn.get("href")) if dlBtn else None,
            "discussionThread": self.absUrl(threadBtn.get("href")) if threadBtn else None,
            "virustotal": vtLink.get("href") if vtLink else None,
        }

    def downloadFile(self, urlOrPath: str, filename: Optional[str] = None, saveDir: Optional[str] = None) -> dict[str, Any]:
        targetDir = Path(saveDir) if saveDir else self.downloadDir
        targetDir.mkdir(parents=True, exist_ok=True)

        resp = self.http.get(urlOrPath, allow_redirects=True, stream=True)
        ctype = resp.headers.get("Content-Type", "")
        if resp.status_code in (401, 403) or (
            "text/html" in ctype and "attachment" not in resp.headers.get("Content-Disposition", "").lower()
        ):
            sp = self.soup(resp.text)
            err = self.extractError(sp) or "Authentication or permission required to download this file."
            return {"ok": False, "statusCode": resp.status_code, "error": err, "url": resp.url}

        if not filename:
            cd = resp.headers.get("Content-Disposition", "")
            m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', cd, re.IGNORECASE)
            if m:
                filename = os.path.basename(m.group(1).strip())
            else:
                pathPart = urlparse(resp.url).path.rstrip("/").split("/")[-1] or "download.bin"
                filename = pathPart

        dest = targetDir / filename
        totalBytes = 0
        with open(dest, "wb") as fh:
            for chunk in resp.iter_content(chunk_size=65536):
                if chunk:
                    fh.write(chunk)
                    totalBytes += len(chunk)

        return {
            "ok": True,
            "filePath": str(dest),
            "filename": filename,
            "bytes": totalBytes,
            "contentType": ctype,
            "url": resp.url,
        }

    def search(self, query: str, searchType: str = "all", page: int = 1) -> dict[str, Any]:
        token = self.getCsrf("/search/")
        params: dict[str, Any] = {"keywords": query, "_xfToken": token}
        if searchType != "all":
            params["t"] = searchType
        resp = self.http.post("/search/search", data=params, allow_redirects=True)
        if resp.status_code == 403:
            return {"ok": False, "statusCode": 403, "error": "Search requires permission or login."}

        if page > 1 and "/search/" in resp.url:
            resp = self.http.get(f"{resp.url}&page={page}" if "?" in resp.url else f"{resp.url}?page={page}")

        sp = self.soup(resp.text)
        results = []
        for row in sp.select(".block-row"):
            titleA = row.select_one(".contentRow-title a")
            snippetEl = row.select_one(".contentRow-snippet")
            authorEl = row.select_one(".contentRow-minor .username")
            if titleA:
                results.append(
                    {
                        "title": titleA.get_text(strip=True),
                        "url": self.absUrl(titleA.get("href")),
                        "snippet": snippetEl.get_text(" ", strip=True) if snippetEl else None,
                        "author": authorEl.get_text(strip=True) if authorEl else None,
                    }
                )
        return {
            "ok": True,
            "url": resp.url,
            "pagination": self.extractPagination(sp),
            "results": results,
        }

    def getMember(self, memberIdOrUrl: str | int) -> dict[str, Any]:
        url = f"/members/{memberIdOrUrl}/" if str(memberIdOrUrl).isdigit() else str(memberIdOrUrl)
        resp = self.http.get(url)
        sp = self.soup(resp.text)
        if resp.status_code == 403:
            return {"ok": False, "statusCode": 403, "error": "Viewing this member profile requires login."}
        nameEl = sp.select_one(".memberHeader-name .username")
        titleEl = sp.select_one(".memberHeader-banners, .userTitle")
        stats = {}
        for dl in sp.select(".memberHeader-stats dl"):
            dt = dl.select_one("dt")
            dd = dl.select_one("dd")
            if dt and dd:
                stats[dt.get_text(strip=True)] = dd.get_text(strip=True)
        return {
            "ok": True,
            "username": nameEl.get_text(strip=True) if nameEl else None,
            "role": titleEl.get_text(" ", strip=True) if titleEl else None,
            "stats": stats,
            "url": resp.url,
        }

    def replyThread(self, threadId: int, message: str) -> dict[str, Any]:
        token = self.getCsrf(f"/threads/{threadId}/")
        resp = self.http.post(
            f"/threads/{threadId}/add-reply",
            data={"_xfToken": token, "message": message, "_xfResponseType": "json"},
            headers={"X-Requested-With": "XMLHttpRequest", "Referer": f"{self.baseUrl}/threads/{threadId}/"},
        )
        return self.parseXfJsonOrHtml(resp)

    def createThread(self, forumId: int, title: str, message: str, prefixId: Optional[int] = None) -> dict[str, Any]:
        token = self.getCsrf(f"/forums/{forumId}/post-thread")
        data: dict[str, Any] = {
            "_xfToken": token,
            "title": title,
            "message": message,
            "_xfResponseType": "json",
        }
        if prefixId is not None:
            data["prefix_id"] = str(prefixId)
        resp = self.http.post(
            f"/forums/{forumId}/post-thread",
            data=data,
            headers={"X-Requested-With": "XMLHttpRequest", "Referer": f"{self.baseUrl}/forums/{forumId}/post-thread"},
        )
        return self.parseXfJsonOrHtml(resp)

    def reactPost(self, postId: int, reactionId: int = 1) -> dict[str, Any]:
        token = self.getCsrf("/")
        resp = self.http.post(
            f"/posts/{postId}/react",
            params={"reaction_id": reactionId},
            data={"_xfToken": token, "_xfResponseType": "json"},
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        return self.parseXfJsonOrHtml(resp)

    def listConversations(self, page: int = 1) -> dict[str, Any]:
        url = f"/conversations/page-{page}" if page > 1 else "/conversations/"
        resp = self.http.get(url)
        if resp.status_code == 403:
            return {"ok": False, "statusCode": 403, "error": "Conversations require login."}
        sp = self.soup(resp.text)
        items = []
        for item in sp.select(".structItem--conversation"):
            a = item.select_one(".structItem-title a")
            if a:
                items.append({"title": a.get_text(strip=True), "url": self.absUrl(a.get("href"))})
        return {"ok": True, "conversations": items, "pagination": self.extractPagination(sp)}

    def startConversation(self, recipients: str, title: str, message: str) -> dict[str, Any]:
        token = self.getCsrf("/conversations/add")
        resp = self.http.post(
            "/conversations/add",
            data={
                "_xfToken": token,
                "recipients": recipients,
                "title": title,
                "message": message,
                "_xfResponseType": "json",
            },
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        return self.parseXfJsonOrHtml(resp)

    def listNotifications(self) -> dict[str, Any]:
        resp = self.http.get("/account/alerts")
        if resp.status_code == 403:
            return {"ok": False, "statusCode": 403, "error": "Alerts require login."}
        sp = self.soup(resp.text)
        alerts = [a.get_text(" ", strip=True) for a in sp.select(".alert .fauxBlockLink-blockLink, .listHeap .contentRow-main")]
        return {"ok": True, "alerts": alerts}

    def parseXfJsonOrHtml(self, resp: Any) -> dict[str, Any]:
        try:
            data = resp.json()
            if data.get("status") == "ok" or data.get("redirect"):
                return {"ok": True, "data": data}
            return {"ok": False, "statusCode": resp.status_code, "errors": data.get("errors") or data}
        except Exception:
            sp = self.soup(resp.text)
            err = self.extractError(sp)
            return {
                "ok": resp.ok and not err,
                "statusCode": resp.status_code,
                "error": err,
                "url": resp.url,
            }
