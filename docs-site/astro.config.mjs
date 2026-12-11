import { defineConfig } from "astro/config";
import starlight from "@astrojs/starlight";

export default defineConfig({
  site: process.env.SITE_URL || "https://nestapi-org.github.io",
  base: process.env.BASE_PATH || "/",
  integrations: [
    starlight({
      title: "NestAPI",
      description:
        "High-speed Python backend framework combining Django-inspired domain apps, NestJS OOP IoC architecture, FastAPI ASGI speed, and super-powered Prisma ORM.",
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
            { label: "1. Introduction & Overview", slug: "docs/getting-started" },
            { label: "2. Installation & Setup", slug: "docs/installation" },
            { label: "3. Project Initialization & CLI", slug: "docs/cli" },
            { label: "4. Project Architecture", slug: "docs/project-structure" },
          ],
        },
        {
          label: "Core Framework",
          items: [
            { label: "5. Routing & Controllers", slug: "docs/controllers" },
            { label: "6. Services & Dependency Injection", slug: "docs/dependency-injection" },
            { label: "7. Guards & Pure-ASGI Middleware", slug: "docs/aop-lifecycle" },
            { label: "8. Request Validation & Serialization", slug: "docs/type-safety" },
            { label: "Apps & Modules (@App / @Global)", slug: "docs/modules" },
          ],
        },
        {
          label: "Data & Configuration",
          items: [
            { label: "9. Prisma ORM Integration", slug: "docs/prisma-orm" },
            { label: "10. Database Configuration", slug: "docs/database-configuration" },
            { label: "11. Environment Variables", slug: "docs/configuration" },
            { label: "DataLoader, Profiler & Pagination", slug: "docs/n-plus-one-and-pagination" },
          ],
        },
        {
          label: "Security, Errors & OpenAPI",
          items: [
            { label: "12. Authentication & Authorization", slug: "docs/authentication" },
            { label: "13. Exception Handling", slug: "docs/exception-handling" },
            { label: "14. API Documentation (OpenAPI)", slug: "docs/api-documentation" },
          ],
        },
        {
          label: "Testing, Production & Ecosystem",
          items: [
            { label: "15. Testing", slug: "docs/testing" },
            { label: "16. Production Deployment", slug: "docs/production-deployment" },
            { label: "17. Advanced Usage & Ecosystem", slug: "docs/advanced-usage" },
            { label: "18. CLI Reference", slug: "docs/cli-reference" },
          ],
        },
        {
          label: "Guides & Reference",
          items: [
            { label: "19. Best Practices", slug: "docs/best-practices" },
            { label: "20. Troubleshooting", slug: "docs/troubleshooting" },
            { label: "API Reference", slug: "docs/api-reference" },
            { label: "Task Manager Example", slug: "docs/example-task-manager" },
          ],
        },
      ],
    }),
  ],
});
