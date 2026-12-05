# HackVsHack.net MCP Server

Request-based Python MCP server for **hackvshack.net** (XenForo 2.3) with Cloudflare bypass (`cloudscraper`), persistent cookies, and Google Translate integration.

## Setup

```bash
pip install -e .
```

## MCP Client Configuration

```json
{
  "mcpServers": {
    "hackvshack": {
      "command": "python",
      "args": ["-m", "hackvshack_mcp.server"],
      "cwd": "c:/Users/Tyler/Documents/Shared/hackvshack mcp"
    }
  }
}
```
