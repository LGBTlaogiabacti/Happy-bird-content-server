import { config as authConfig } from '../lib/auth.mjs';
import { ghConfig } from '../lib/github.mjs';
import { json } from '../lib/http.mjs';

export const config = { path: '/api/health' };

// Public: reports only whether things are configured (booleans), never a value.
export default async () => json(200, { ok: true, admin_configured: authConfig().ready, github_configured: ghConfig().ready });
