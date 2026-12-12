import type { Company } from "./whop.ts";

// The store's agents.md: what an agent can do here, plus install snippets. Plain, visible text only.
// `endpoint` is the URL this was fetched under; `routeEndpoint` is the same store by its whop.com route.
export function agentsMd(company: Company, endpoint: string, routeEndpoint = endpoint): string {
  const name = `whop-${company.route}`;
  const alias = routeEndpoint !== endpoint ? `\n- **Same store by its whop.com route:** ${routeEndpoint}` : "";
  return `# ${company.title}: for AI agents

${company.description ?? ""}

This store has an MCP server. Use it instead of browsing the store page.

- **Endpoint:** ${endpoint} (Streamable HTTP, no sign-in)${alias}
- **Tools:** \`search_products\`, \`list_plans\`, \`get_plan\`, \`get_reviews\`, \`get_policies\`, \`create_checkout_link\`
- **Buying:** \`create_checkout_link\` returns a link. A person opens it and pays. Agents cannot pay.

## Install

Claude Code:
\`\`\`bash
claude mcp add --transport http ${name} ${endpoint}
\`\`\`

Claude (web or desktop): Settings → Connectors → Add custom connector → paste \`${endpoint}\`.

Cursor (\`~/.cursor/mcp.json\`):
\`\`\`json
{ "mcpServers": { "${name}": { "url": "${endpoint}" } } }
\`\`\`

ChatGPT: in developer mode, add a connector with the URL \`${endpoint}\`.
`;
}
