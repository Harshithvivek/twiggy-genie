# Twiggy Genie Architecture

The React frontend sends authenticated chat requests to FastAPI. The Genie route uses an OpenAI-compatible tool-calling model and invokes exactly the eight registered MCP tools. The MCP server is mounted by FastAPI at `/mcp` using Streamable HTTP.

```text
React/Vite -> /api/genie/chat -> Model tool loop -> MCP tools
                                                   |
                                                   v
Existing FastAPI commerce routes/services -> SQLAlchemy -> PostgreSQL
External MCP client -> /mcp -> MCP bearer authentication -> same services
```

Every MCP request validates the existing JWT. The access-token subject is resolved to a `User` record. Tool operations open normal SQLAlchemy sessions and use cart/order ownership filters. MCP tools never accept user IDs or database prices supplied as user input.
