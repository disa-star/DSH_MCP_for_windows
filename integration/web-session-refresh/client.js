window.__ModuleLoader__.load({
  id: "dsh-local-web-session-refresh",
  factory: () => ({
    name: "web-session-refresh",
    inject: ["sessions", "connection"],
    apply(ctx) {
      ctx.effect(() => {
        const sessions = ctx.get("sessions");
        const connection = ctx.get("connection");
        const refresh = () => {
          if (document.visibilityState === "visible" && connection.generation.getSnapshot() !== undefined) {
            void sessions.refresh();
          }
        };
        const timer = window.setInterval(refresh, 30_000);
        document.addEventListener("visibilitychange", refresh);
        window.addEventListener("focus", refresh);
        return () => {
          window.clearInterval(timer);
          document.removeEventListener("visibilitychange", refresh);
          window.removeEventListener("focus", refresh);
        };
      }, "web-session-refresh.catalog");
    },
  }),
});
