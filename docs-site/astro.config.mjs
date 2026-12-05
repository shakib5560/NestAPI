import { defineConfig } from "astro/config";
import starlight from "@astrojs/starlight";

export default defineConfig({
  site: process.env.SITE_URL || "https://shakib5560.github.io",
  base: process.env.BASE_PATH || "/NestAPI",
  integrations: [
    starlight({
      title: "NestAPI",
      description:
        "Enterprise-grade, NestJS-inspired Python backend framework with modular DI, Prisma ORM, JWT auth, config management, N+1 prevention, and a full-featured CLI.",
      favicon: "/nestapi.svg",
      logo: {
        light: "./src/assets/nestapi.svg",
        dark: "./src/assets/nestapi_white.svg",
        replacesTitle: false,
      },
      social: {
        github: "https://github.com/shakib5560/NestAPI",
      },
      customCss: ["./src/styles/custom.css"],
      sidebar: [
        {
          label: "Getting Started",
          items: [
            { label: "Introduction & Installation", slug: "docs/getting-started" },
            { label: "Project Structure", slug: "docs/project-structure" },
            { label: "CLI Reference", slug: "docs/cli" },
          ],
        },
        {
          label: "Core Concepts",
          items: [
            { label: "Apps & Hybrid Architecture", slug: "docs/apps" },
            { label: "Modules & @Global()", slug: "docs/modules" },
            { label: "Dependency Injection (@Injectable)", slug: "docs/dependency-injection" },
            { label: "Controllers & Routing", slug: "docs/controllers" },
          ],
        },
        {
          label: "Request Lifecycle & AOP",
          items: [
            { label: "Guards, Interceptors & Filters", slug: "docs/aop-lifecycle" },
            { label: "Middlewares & App Lifecycle Hooks", slug: "docs/middlewares-and-hooks" },
          ],
        },
        {
          label: "Infrastructure",
          items: [
            { label: "Configuration & Environment", slug: "docs/configuration" },
            { label: "Authentication & JWT", slug: "docs/authentication" },
          ],
        },
        {
          label: "Database & Optimization",
          items: [
            { label: "Prisma ORM & @Transactional", slug: "docs/prisma-orm" },
            { label: "DataLoader, Profiler & Pagination", slug: "docs/n-plus-one-and-pagination" },
          ],
        },
        {
          label: "Type Safety & Concurrency",
          items: [
            { label: "Strict DTOs & Typed Responses", slug: "docs/type-safety" },
            { label: "Async Context & Concurrency", slug: "docs/concurrency" },
          ],
        },
        {
          label: "Reference & Examples",
          items: [
            { label: "API Reference", slug: "docs/api-reference" },
            { label: "Task Manager Example", slug: "docs/example-task-manager" },
          ],
        },
      ],
    }),
  ],
});
