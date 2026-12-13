// Vercel entrypoint: exports the Express app (server.ts skips app.listen when VERCEL is set).
import app from "./src/server.js";

export default app;
