// Hosted store MCP servers: https://<site>/mcp/<whop-store-slug>
import { handle } from "../../mcp/src/handler.ts";

export default (req: Request) => handle(req);

export const config = { path: ["/mcp/:store", "/mcp/:store/agents.md", "/mcp/:store/llms.txt"] };
