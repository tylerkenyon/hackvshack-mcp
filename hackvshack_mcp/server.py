from __future__ import annotations

import os
from typing import Any, Optional

from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer

from .client import HackVsHackClient
from .translator import GoogleTranslator

load_dotenv()

mcp = MCPServer(
    "hackvshack-net",
    instructions=(
        "Request-based MCP server for hackvshack.net (XenForo 2.3). "
        "Handles Cloudflare bypass automatically and integrates Google Translate."
    ),
)

client = HackVsHackClient()
translator = GoogleTranslator(
    defaultTarget=os.getenv("HACKVSHACK_TRANSLATE_TARGET", "en"),
    enabled=os.getenv("HACKVSHACK_AUTO_TRANSLATE", "false").lower() in ("1", "true", "yes"),
)


def maybeTranslate(payload: Any, translate: bool = False, targetLang: Optional[str] = None) -> Any:
    if not translate:
        return payload
    return translator.translateFields(payload, targetLang=targetLang)


@mcp.tool()
def sessionStatus() -> dict[str, Any]:
    return client.getSessionStatus()


@mcp.tool()
def login(
    usernameOrEmail: str,
    password: str,
    remember: bool = True,
    twofaCode: Optional[str] = None,
) -> dict[str, Any]:
    return client.login(
        usernameOrEmail=usernameOrEmail,
        password=password,
        remember=remember,
        twofaCode=twofaCode,
    )


@mcp.tool()
def logout() -> dict[str, Any]:
    return client.logout()


@mcp.tool()
def inspectRegisterForm() -> dict[str, Any]:
    return client.inspectRegisterForm()


@mcp.tool()
def register(
    username: str,
    email: str,
    password: str,
    hcaptchaToken: Optional[str] = None,
    captchaApiKey: Optional[str] = None,
    captchaProvider: str = "2captcha",
) -> dict[str, Any]:
    return client.register(
        username=username,
        email=email,
        password=password,
        hcaptchaToken=hcaptchaToken,
        captchaApiKey=captchaApiKey,
        captchaProvider=captchaProvider,
    )


@mcp.tool()
def listForums(translate: bool = False, targetLang: str = "en") -> dict[str, Any]:
    data = client.listForums()
    return maybeTranslate(data, translate=translate, targetLang=targetLang)


@mcp.tool()
def getForum(
    forumIdOrUrl: str,
    page: int = 1,
    translate: bool = False,
    targetLang: str = "en",
) -> dict[str, Any]:
    data = client.getForum(forumIdOrUrl, page=page)
    return maybeTranslate(data, translate=translate, targetLang=targetLang)


@mcp.tool()
def getWhatsNew(
    section: str = "posts",
    page: int = 1,
    translate: bool = False,
    targetLang: str = "en",
) -> dict[str, Any]:
    data = client.getWhatsNew(section=section, page=page)
    return maybeTranslate(data, translate=translate, targetLang=targetLang)


@mcp.tool()
def getThread(
    threadIdOrUrl: str,
    page: int = 1,
    translate: bool = False,
    targetLang: str = "en",
) -> dict[str, Any]:
    data = client.getThread(threadIdOrUrl, page=page)
    return maybeTranslate(data, translate=translate, targetLang=targetLang)


@mcp.tool()
def listResources(
    page: int = 1,
    categoryId: Optional[int] = None,
    translate: bool = False,
    targetLang: str = "en",
) -> dict[str, Any]:
    data = client.listResources(page=page, categoryId=categoryId)
    return maybeTranslate(data, translate=translate, targetLang=targetLang)


@mcp.tool()
def getResource(
    resourceIdOrUrl: str,
    translate: bool = False,
    targetLang: str = "en",
) -> dict[str, Any]:
    data = client.getResource(resourceIdOrUrl)
    return maybeTranslate(data, translate=translate, targetLang=targetLang)


@mcp.tool()
def downloadFile(
    urlOrPath: str,
    filename: Optional[str] = None,
    saveDir: Optional[str] = None,
) -> dict[str, Any]:
    return client.downloadFile(urlOrPath=urlOrPath, filename=filename, saveDir=saveDir)


@mcp.tool()
def searchForum(
    query: str,
    searchType: str = "all",
    page: int = 1,
    translate: bool = False,
    targetLang: str = "en",
) -> dict[str, Any]:
    data = client.search(query, searchType=searchType, page=page)
    return maybeTranslate(data, translate=translate, targetLang=targetLang)


@mcp.tool()
def getMember(
    memberIdOrUrl: str,
    translate: bool = False,
    targetLang: str = "en",
) -> dict[str, Any]:
    data = client.getMember(memberIdOrUrl)
    return maybeTranslate(data, translate=translate, targetLang=targetLang)


@mcp.tool()
def replyThread(
    threadId: int,
    message: str,
    translateToLang: Optional[str] = None,
) -> dict[str, Any]:
    body = translator.translateText(message, targetLang=translateToLang) if translateToLang else message
    return client.replyThread(threadId=threadId, message=body)


@mcp.tool()
def createThread(
    forumId: int,
    title: str,
    message: str,
    prefixId: Optional[int] = None,
    translateToLang: Optional[str] = None,
) -> dict[str, Any]:
    t = translator.translateText(title, targetLang=translateToLang) if translateToLang else title
    m = translator.translateText(message, targetLang=translateToLang) if translateToLang else message
    return client.createThread(forumId=forumId, title=t, message=m, prefixId=prefixId)


@mcp.tool()
def reactPost(postId: int, reactionId: int = 1) -> dict[str, Any]:
    return client.reactPost(postId=postId, reactionId=reactionId)


@mcp.tool()
def listConversations(page: int = 1, translate: bool = False, targetLang: str = "en") -> dict[str, Any]:
    return maybeTranslate(client.listConversations(page=page), translate=translate, targetLang=targetLang)


@mcp.tool()
def startConversation(
    recipients: str,
    title: str,
    message: str,
    translateToLang: Optional[str] = None,
) -> dict[str, Any]:
    t = translator.translateText(title, targetLang=translateToLang) if translateToLang else title
    m = translator.translateText(message, targetLang=translateToLang) if translateToLang else message
    return client.startConversation(recipients=recipients, title=t, message=m)


@mcp.tool()
def listNotifications(translate: bool = False, targetLang: str = "en") -> dict[str, Any]:
    return maybeTranslate(client.listNotifications(), translate=translate, targetLang=targetLang)


@mcp.tool()
def translateText(
    text: str,
    targetLang: str = "en",
    sourceLang: str = "auto",
) -> dict[str, Any]:
    return translator.translate(text=text, targetLang=targetLang, sourceLang=sourceLang)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
