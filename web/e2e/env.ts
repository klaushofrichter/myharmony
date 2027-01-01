export const PORT = Number(process.env.E2E_PORT ?? 8765); // set it to run two at once
export const BASE = `http://127.0.0.1:${PORT}`;
export const SECRET = 'e2e-secret';
