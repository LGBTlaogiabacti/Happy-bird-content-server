#!/usr/bin/env node
// Prints the value for the ADMIN_PASSWORD_HASH environment variable. The password is read from stdin or an interactive prompt,
// never from the command line (shell history) and never written to a file.
import { createInterface } from 'node:readline';
import { hashPassword } from '../netlify/lib/auth.mjs';

const rl = createInterface({ input: process.stdin, output: process.stderr, terminal: process.stdin.isTTY });
rl.question('Admin password (min 12 characters): ', async (pw) => {
  rl.close();
  if (pw.length < 12) { console.error('Use at least 12 characters.'); process.exit(1); }
  console.log(await hashPassword(pw));
});
