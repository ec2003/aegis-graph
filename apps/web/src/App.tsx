import type { JSX } from "react";

/**
 * Sprint 0 accessible SPA shell (ADR-0014).
 *
 * Security invariants:
 * - Access tokens live strictly in memory (never localStorage or sessionStorage).
 * - Refresh tokens are managed exclusively via HttpOnly cookies on /v1/auth.
 */
export function App(): JSX.Element {
  return (
    <div>
      <a href="#main-content">Skip to main content</a>
      <header>
        <h1>AegisGraph</h1>
      </header>
      <main id="main-content">
        <section aria-labelledby="workspace-status-heading">
          <h2 id="workspace-status-heading">Verification Workspace</h2>
          <p>
            Enterprise hybrid Graph RAG and agentic analytics platform. Sprint 0 static SPA shell
            ready for verification viewer and admin console views.
          </p>
        </section>
      </main>
    </div>
  );
}
