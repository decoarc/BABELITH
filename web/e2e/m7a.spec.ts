import { expect, test, type Locator } from "@playwright/test";

const BOOTSTRAP = process.env.BABELITH_E2E_URL ?? "";
const ROOT = process.env.BABELITH_E2E_ROOT ?? "";
const COURSE = process.env.BABELITH_E2E_COURSE ?? "";

async function progress(row: Locator): Promise<number> {
  const now = await row.getByRole("progressbar").getAttribute("aria-valuenow");
  return Number(now ?? "0");
}

test("M7a gate: import, create, watch, pause, export, stop", async ({ page }) => {
  test.skip(!BOOTSTRAP || !ROOT || !COURSE, "run through tests/e2e/test_m7a_ui_e2e.py");
  // No network mocking anywhere in this file: every request hits the real server.

  // 1. bootstrap → dashboard with the worker running
  await page.goto(BOOTSTRAP);
  await expect(page.getByRole("heading", { level: 1, name: "Painel" })).toBeVisible();
  const rail = page.getByRole("complementary");
  await expect(rail.getByText("Rodando", { exact: true })).toBeVisible({ timeout: 60_000 });

  // 2. authorize the root, browse to the course, preview and import
  await page.getByRole("link", { name: "Biblioteca" }).click();
  await page.getByLabel("Caminho da pasta").fill(ROOT);
  await page.getByRole("button", { name: "Autorizar pasta" }).click();
  await page.getByRole("button", { name: COURSE }).click();
  await page.getByRole("button", { name: "Ver prévia" }).click();
  await expect(page.getByText("2 vídeos serão importados")).toBeVisible();
  await page.getByRole("button", { name: "Importar", exact: true }).click();
  await expect(page.getByText("2 importados")).toBeVisible();
  await page.getByRole("link", { name: "Abrir curso" }).click();
  await expect(page.getByRole("heading", { level: 1, name: COURSE })).toBeVisible();

  // 3. create the course's jobs: en → pt-BR, full dubbing, profile fake
  await page.getByRole("link", { name: "Criar jobs do curso" }).click();
  await page.getByLabel("Idioma original").selectOption("en");
  await page.getByLabel("Dublagem completa").check();
  await page.getByLabel("Perfil").selectOption("fake");
  await page.getByRole("button", { name: "Criar jobs" }).click();
  await expect(page.getByText("Criado")).toHaveCount(2);
  await page.getByRole("link", { name: "Ver na Fila" }).click();

  // 4. progress rises without a reload (SSE)
  const rows = page.locator("tbody tr");
  await expect(rows).toHaveCount(2);
  const first = rows.nth(0);
  const second = rows.nth(1);
  const navigations: string[] = [];
  page.on("framenavigated", (f) => f === page.mainFrame() && navigations.push(f.url()));
  const start = await progress(first);
  await expect.poll(() => progress(first), { timeout: 120_000 }).toBeGreaterThan(start);
  expect(navigations).toEqual([]);

  // 5. pause the second job, see it paused, resume it, see it moving again
  await second.getByRole("button", { name: "Pausar" }).click();
  await expect(second.getByText(/^Paus(ado|ando)$/)).toBeVisible();
  await expect(second.getByText("Pausado", { exact: true })).toBeVisible({ timeout: 120_000 });
  await second.getByRole("button", { name: "Retomar" }).click();
  await expect(second.getByText(/^(Na fila|Processando|Concluído)/)).toBeVisible();

  // 6. the first job finishes; export from its detail page and see the MKV
  await expect(first.getByText(/^Concluído/)).toBeVisible({ timeout: 240_000 });
  await first.getByRole("link").first().click();
  await page.getByRole("button", { name: "Exportar" }).click();
  await expect(page.getByText(/\.mkv$/)).toBeVisible({ timeout: 120_000 });

  // 7. stop the worker from the UI
  await page.goto(new URL("/fila", BOOTSTRAP).toString());
  await expect(rows.nth(1).getByText(/^Concluído/)).toBeVisible({ timeout: 240_000 });
  await rail.getByRole("button", { name: "Parar processamento" }).click();
  await expect(rail.getByText("Parado", { exact: true })).toBeVisible({ timeout: 150_000 });
});
