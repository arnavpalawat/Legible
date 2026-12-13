// Hosted store MCP servers: https://<site>/mcp/<store> (whop.com route, <sub>.whop.site, or biz_ id),
// and the public pay page for people: https://<site>/pay/<store>/<plan_id> (src/pay-page.ts).
import { handle } from "../../src/handler.ts";

export default (req: Request) => handle(req);

export const config = { path: ["/mcp/:store", "/mcp/:store/agents.md", "/mcp/:store/llms.txt", "/mcp/:store/bilt-checkout/:token", "/pay/*"] };
