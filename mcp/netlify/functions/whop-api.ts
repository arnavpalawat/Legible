// Sign in with Whop, Legible Pro status, the paid fix pack and Whop's payment.succeeded webhook: /api/whop/*
// (see src/whop-api.ts). Same origin as the web app at /app/, so the session cookie stays first-party.
import { handle } from "../../src/handler.ts";

export default (req: Request) => handle(req);

export const config = { path: ["/api/whop/*"] };
