// Cliente de la API. Los tipos salen de schema.ts, generado desde el OpenAPI del backend
// (`npm run gen-api` tras `rovlab openapi -o openapi.json`).
import type { components } from "./schema";

export type S = components["schemas"];

export type Rov = S["RovOut"];
export type RovIn = S["RovIn"];
export type ConfigurationSummary = S["ConfigurationSummary"];
export type Configuration = S["ConfigurationOut"];
export type Component = S["ComponentOut"];
export type ComponentIn = S["ComponentIn"];
export type ComponentPatch = S["ComponentPatch"];
export type ComponentFields = S["ComponentFields"];
export type ExternalLoad = S["ExternalLoadOut"];
export type ExternalLoadIn = S["ExternalLoadFields"];
export type ExternalLoadPatch = S["ExternalLoadPatch"];
export type EnvironmentPreset = S["EnvironmentOut"];
export type Result = S["ResultOut"];
export type Contribution = S["ContributionOut"];
export type Notice = S["NoticeOut"];
export type ImportPreview = S["ImportPreviewOut"];
export type AuditEvent = S["AuditEventOut"];
export type DisplacementType = S["DisplacementType"];
export type Source = S["Source"];
export type Severity = S["Severity"];
export type Uncertainty = S["UncertaintyOut"];
export type Band = S["BandOut"];
export type Sensitivity = S["SensitivityOut"];
export type User = S["UserOut"];
export type Role = S["Role"];
export type AuthStatus = S["AuthStatus"];
export type SolverSettings = S["SolverSettings"];
export type MountPoint = S["MountPointIn"];
export type Movable = S["MovableIn"];
export type Objective = S["ObjectiveIn"];
export type Minimize = S["Minimize"];
export type SolveResult = S["SolveOut"];
export type Alternative = S["AlternativeOut"];
export type ResultSummary = S["ResultSummaryOut"];
export type ScenarioIn = S["ScenarioIn"];
export type Comparison = S["CompareOut"];
export type ComponentDiff = S["ComponentDiffOut"];
export type TestSession = S["TestSessionOut"];
export type TestSessionIn = S["TestSessionIn"];
export type TestSessionSummary = S["TestSessionSummary"];
export type RovTests = S["RovTestsOut"];
export type Measurement = S["MeasurementOut"];
export type MeasurementData = Measurement["data"];
export type MeasurementKind = MeasurementData["kind"];
export type Analysis = S["AnalysisOut"];
export type AnalysisComparison = S["ComparisonOut"];
export type AnalysisAdjustment = S["AdjustmentOut"];
export type AddedItem = S["AddedItemIn"];
export type Attachment = S["AttachmentOut"];
export type Report = S["ReportOut"];
export type ReportSummary = S["ReportSummary"];
export type ReportContent = S["ReportContent"];
export type ReportKind = ReportSummary["kind"];
export type ReportVerification = S["VerifyOut"];
export type Surface = S["SurfaceOut"];
export type Silhouette = S["SilhouetteOut"];
export type ShapesImport = S["ShapesImportOut"];
export type TimelineEntry = S["TimelineEntry"];
export type Material = S["MaterialOut"];
export type MaterialIn = S["MaterialIn"];
export type CatalogItem = S["CatalogItemOut"];
export type CatalogItemIn = S["CatalogItemIn"];
export type WaterDensity = S["WaterDensityOut"];
export type StepModelSummary = S["StepModelSummary"];
export type StepModel = S["StepModelOut"];
export type StepSettings = S["StepSettings"];
export type StepOptions = S["StepOptions"];
export type RuleRow = S["RuleRow"];
export type StepJob = S["JobOut"];
export type StepPreview = S["StepPreviewOut"];
export type StepPreviewComponent = S["PreviewComponent"];
export type StepResult = S["StepResultOut"];
export type MeasurementPlan = S["MeasurementPlanOut"];
export type PlanStep = S["PlanStepOut"];
export type WorkshopEntry = S["WorkshopEntry"];
export type WorkshopPreview = S["WorkshopPreviewOut"];
export type WorkshopFigures = S["WorkshopFigures"];
export type Question = S["QuestionOut"];
export type QuestionStatus = Question["status"];
/** Curva de compresión: [profundidad m, volumen / volumen en superficie][]. */
export type CompressionCurve = [number, number][];
export type Vec3 = [number, number, number];

/** Evento que se lanza cuando la API responde 401 (sesión caducada o cerrada). */
export const UNAUTHORIZED_EVENT = "rovlab:unauthorized";

/** Error de la API con el mensaje legible que devuelve FastAPI en `detail`. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

function detailMessage(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      // Errores de validación de Pydantic: [{loc, msg}, …]
      return detail
        .map((d: { loc?: unknown[]; msg?: string }) => {
          const where = (d.loc ?? []).filter((x) => x !== "body").join(".");
          return where ? `${where}: ${d.msg}` : (d.msg ?? "");
        })
        .join("; ");
    }
  }
  return fallback;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method, headers: {} };
  if (body instanceof FormData) {
    init.body = body;
  } else if (body !== undefined) {
    init.body = JSON.stringify(body);
    (init.headers as Record<string, string>)["Content-Type"] = "application/json";
  }
  const response = await fetch(`/api/v1${path}`, init);
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  const data: unknown = text ? JSON.parse(text) : undefined;
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith("/auth/")) {
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    }
    throw new ApiError(response.status, detailMessage(data, `Error ${response.status}`));
  }
  return data as T;
}

function query(params: Record<string, string | number | null | undefined>): string {
  const entries = Object.entries(params).filter(
    (e): e is [string, string | number] => e[1] !== null && e[1] !== undefined,
  );
  return entries.length ? `?${new URLSearchParams(entries.map(([k, v]) => [k, String(v)]))}` : "";
}

/** Agua con la que calcular: un preajuste o una densidad a medida. */
export type WaterChoice = { environmentId: number } | { rho: number };

function waterParams(water: WaterChoice): Record<string, number> {
  return "environmentId" in water ? { environment_id: water.environmentId } : { rho: water.rho };
}

/** Agua para el cuerpo de un informe: `environment_id` o `rho`. */
export function waterBody(water: WaterChoice): Partial<Record<"environment_id" | "rho", number>> {
  return "environmentId" in water ? { environment_id: water.environmentId } : { rho: water.rho };
}

/** Sube un fichero (un STEP, una copia) con el progreso de la subida (fetch no lo da). */
function uploadWithProgress<T>(path: string, form: FormData, onProgress: (fraction: number) => void): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/v1${path}`);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(e.loaded / e.total);
    };
    xhr.onerror = () => reject(new ApiError(0, "No se ha podido subir el fichero (¿servidor caído?)"));
    xhr.onload = () => {
      let data: unknown;
      try {
        data = xhr.responseText ? JSON.parse(xhr.responseText) : undefined;
      } catch {
        data = undefined;
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data as T);
      else {
        if (xhr.status === 401) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
        reject(new ApiError(xhr.status, detailMessage(data, `Error ${xhr.status}`)));
      }
    };
    xhr.send(form);
  });
}

export const api = {
  authStatus: () => request<AuthStatus>("GET", "/auth/status"),
  setup: (body: { username: string; password: string; display_name?: string }) =>
    request<User>("POST", "/auth/setup", body),
  login: (body: { username: string; password: string }) =>
    request<User>("POST", "/auth/login", body),
  logout: () => request<void>("POST", "/auth/logout"),
  changePassword: (body: { current_password: string; new_password: string }) =>
    request<void>("POST", "/me/password", body),
  users: () => request<User[]>("GET", "/users"),
  createUser: (body: S["UserIn"]) => request<User>("POST", "/users", body),
  updateUser: (id: number, body: S["UserPatch"]) => request<User>("PATCH", `/users/${id}`, body),

  environments: () => request<EnvironmentPreset[]>("GET", "/environments"),

  rovs: () => request<Rov[]>("GET", "/rovs"),
  rov: (id: number) => request<Rov>("GET", `/rovs/${id}`),
  createRov: (body: RovIn) => request<Rov>("POST", "/rovs", body),
  updateRov: (id: number, body: Partial<RovIn>) => request<Rov>("PATCH", `/rovs/${id}`, body),
  deleteRov: (id: number) => request<void>("DELETE", `/rovs/${id}`),

  stepModels: (rovId: number) => request<StepModelSummary[]>("GET", `/rovs/${rovId}/step-models`),
  uploadStep: (rovId: number, file: File, onProgress: (fraction: number) => void) => {
    const form = new FormData();
    form.append("file", file);
    return uploadWithProgress<StepModel>(`/rovs/${rovId}/step-models`, form, onProgress);
  },
  stepModel: (id: number) => request<StepModel>("GET", `/step-models/${id}`),
  deleteStepModel: (id: number) => request<void>("DELETE", `/step-models/${id}`),
  analyzeStep: (id: number) => request<StepJob>("POST", `/step-models/${id}/analyze`),
  saveStepSettings: (id: number, body: StepSettings) =>
    request<StepModel>("PUT", `/step-models/${id}/settings`, body),
  previewStep: (id: number, body: StepSettings) =>
    request<StepPreview>("POST", `/step-models/${id}/preview`, body),
  stepRulesTemplate: (id: number) => request<RuleRow[]>("GET", `/step-models/${id}/rules-template`),
  stepMissingRules: (id: number, body: StepSettings) =>
    request<RuleRow[]>("POST", `/step-models/${id}/missing-rules`, body),
  parseStepRules: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<S["ParsedRulesOut"]>("POST", "/step-rules/parse", form);
  },
  generateStep: (id: number, body: StepSettings) =>
    request<StepJob>("POST", `/step-models/${id}/generate`, body),
  stepJob: (id: number) => request<StepJob | null>("GET", `/step-models/${id}/job`),
  cancelStepJob: (id: number) => request<void>("DELETE", `/step-models/${id}/job`),
  applyStep: (id: number, body: S["ApplyIn"]) =>
    request<Configuration>("POST", `/step-models/${id}/apply`, body),

  configuration: (id: number) => request<Configuration>("GET", `/configurations/${id}`),
  createConfiguration: (rovId: number, body: { name: string; notes?: string }) =>
    request<Configuration>("POST", `/rovs/${rovId}/configurations`, body),
  updateConfiguration: (id: number, body: { name?: string; notes?: string }) =>
    request<Configuration>("PATCH", `/configurations/${id}`, body),
  deleteConfiguration: (id: number) => request<void>("DELETE", `/configurations/${id}`),
  deriveConfiguration: (id: number, body: { name: string; notes?: string }) =>
    request<Configuration>("POST", `/configurations/${id}/derive`, body),
  freezeConfiguration: (id: number) =>
    request<Configuration>("POST", `/configurations/${id}/freeze`),
  audit: (id: number) => request<AuditEvent[]>("GET", `/configurations/${id}/audit`),

  createComponent: (configId: number, body: ComponentIn) =>
    request<Component>("POST", `/configurations/${configId}/components`, body),
  updateComponent: (configId: number, id: number, body: ComponentPatch) =>
    request<Component>("PATCH", `/configurations/${configId}/components/${id}`, body),
  deleteComponent: (configId: number, id: number) =>
    request<void>("DELETE", `/configurations/${configId}/components/${id}`),

  createLoad: (configId: number, body: ExternalLoadIn) =>
    request<ExternalLoad>("POST", `/configurations/${configId}/loads`, body),
  updateLoad: (configId: number, id: number, body: ExternalLoadPatch) =>
    request<ExternalLoad>("PATCH", `/configurations/${configId}/loads/${id}`, body),
  deleteLoad: (configId: number, id: number) =>
    request<void>("DELETE", `/configurations/${configId}/loads/${id}`),

  result: (configId: number, water: WaterChoice, bgMinMm?: number | null, depthM = 0) =>
    request<Result>(
      "GET",
      `/configurations/${configId}/result${query({
        ...waterParams(water),
        bg_min_mm: bgMinMm,
        depth_m: depthM || null,
      })}`,
    ),

  uncertainty: (configId: number, water: WaterChoice, depthM = 0) =>
    request<Uncertainty>(
      "GET",
      `/configurations/${configId}/uncertainty${query({ ...waterParams(water), depth_m: depthM || null })}`,
    ),

  importPreview: (configId: number, file: File, water: WaterChoice) => {
    const form = new FormData();
    form.append("file", file);
    return request<ImportPreview>(
      "POST",
      `/configurations/${configId}/import/preview${query(waterParams(water))}`,
      form,
    );
  },
  importApply: (configId: number, file: File, mode: "replace" | "append") => {
    const form = new FormData();
    form.append("file", file);
    return request<Configuration>(
      "POST",
      `/configurations/${configId}/import${query({ mode })}`,
      form,
    );
  },
  exportUrl: (configId: number, format: "csv" | "xlsx") =>
    `/api/v1/configurations/${configId}/export.${format}`,
  templateUrl: (format: "csv" | "xlsx") => `/api/v1/template.${format}`,

  fleet: (water: WaterChoice, depthM = 0, picks: number[] = []) => {
    const params = new URLSearchParams(Object.entries(waterParams(water)).map(([k, v]) => [k, String(v)]));
    if (depthM) params.append("depth_m", String(depthM));
    for (const id of picks) params.append("pick", String(id));
    return request<S["FleetOut"]>("GET", `/rovs/overview?${params}`);
  },
  compare: (ids: number[], water: WaterChoice, depthM = 0) => {
    const params = new URLSearchParams(ids.map((id) => ["ids", String(id)]));
    for (const [k, v] of Object.entries(waterParams(water))) params.append(k, String(v));
    if (depthM) params.append("depth_m", String(depthM));
    return request<Comparison>("GET", `/configurations/compare?${params}`);
  },
  solverSettings: (rovId: number) =>
    request<SolverSettings>("GET", `/rovs/${rovId}/solver-settings`),
  saveSolverSettings: (rovId: number, body: SolverSettings) =>
    request<SolverSettings>("PUT", `/rovs/${rovId}/solver-settings`, body),
  solve: (configId: number, body: SolverSettings, water: WaterChoice, depthM = 0) =>
    request<SolveResult>(
      "POST",
      `/configurations/${configId}/ballast-solve${query({ ...waterParams(water), depth_m: depthM || null })}`,
      body,
    ),
  createScenario: (configId: number, body: ScenarioIn) =>
    request<Configuration>("POST", `/configurations/${configId}/scenarios`, body),

  rovTests: (rovId: number) => request<RovTests>("GET", `/rovs/${rovId}/test-sessions`),
  createTestSession: (configId: number, body: TestSessionIn) =>
    request<TestSession>("POST", `/configurations/${configId}/test-sessions`, body),
  testSession: (id: number) => request<TestSession>("GET", `/test-sessions/${id}`),
  updateTestSession: (id: number, body: Partial<TestSessionIn>) =>
    request<TestSession>("PATCH", `/test-sessions/${id}`, body),
  deleteTestSession: (id: number) => request<void>("DELETE", `/test-sessions/${id}`),
  addMeasurement: (sessionId: number, body: { data: MeasurementData; instrument?: string; notes?: string }) =>
    request<Measurement>("POST", `/test-sessions/${sessionId}/measurements`, body),
  updateMeasurement: (
    sessionId: number,
    id: number,
    body: { data?: MeasurementData; instrument?: string; notes?: string },
  ) => request<Measurement>("PATCH", `/test-sessions/${sessionId}/measurements/${id}`, body),
  deleteMeasurement: (sessionId: number, id: number) =>
    request<void>("DELETE", `/test-sessions/${sessionId}/measurements/${id}`),
  analysis: (sessionId: number, tolNetKg: number, tolPitchDeg: number) =>
    request<Analysis>(
      "GET",
      `/test-sessions/${sessionId}/analysis${query({ tol_net_kg: tolNetKg, tol_pitch_deg: tolPitchDeg })}`,
    ),
  correctedConfiguration: (
    sessionId: number,
    body: { name: string; adjustments?: { component_id: number; variable: AnalysisAdjustment["variable"] }[] },
  ) => request<Configuration>("POST", `/test-sessions/${sessionId}/corrected-configuration`, body),

  surface: (configId: number, water: WaterChoice) =>
    request<Surface>("GET", `/configurations/${configId}/surface${query(waterParams(water))}`),
  importShapes: (configId: number, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<ShapesImport>("POST", `/configurations/${configId}/shapes`, form);
  },
  deleteShapes: (configId: number) =>
    request<void>("DELETE", `/configurations/${configId}/shapes`),

  uploadAttachment: (sessionId: number, file: File, caption = "") => {
    const form = new FormData();
    form.append("file", file);
    form.append("caption", caption);
    return request<Attachment>("POST", `/test-sessions/${sessionId}/attachments`, form);
  },
  updateAttachment: (id: number, caption: string) =>
    request<Attachment>("PATCH", `/attachments/${id}`, { caption }),
  deleteAttachment: (id: number) => request<void>("DELETE", `/attachments/${id}`),
  attachmentUrl: (id: number) => `/api/v1/attachments/${id}/file`,

  configurationReport: (
    configId: number,
    body: { title: string; notes?: string; bg_min_mm?: number | null; depth_m?: number } & Partial<
      Record<"environment_id" | "rho", number>
    >,
  ) => request<Report>("POST", `/configurations/${configId}/reports`, body),
  testSessionReport: (
    sessionId: number,
    body: { title: string; notes?: string; tol_net_kg: number; tol_pitch_deg: number },
  ) => request<Report>("POST", `/test-sessions/${sessionId}/reports`, body),
  comparisonReport: (
    body: { title: string; notes?: string; configuration_ids: number[] } & Partial<
      Record<"environment_id" | "rho", number>
    >,
  ) => request<Report>("POST", "/reports/comparison", body),
  rovReports: (rovId: number) => request<ReportSummary[]>("GET", `/rovs/${rovId}/reports`),
  report: (id: number) => request<Report>("GET", `/reports/${id}`),
  verifyReport: (id: number) => request<ReportVerification>("POST", `/reports/${id}/verify`),
  deleteReport: (id: number) => request<void>("DELETE", `/reports/${id}?confirm=true`),
  reportFileUrl: (id: number, sha256: string) => `/api/v1/reports/${id}/files/${sha256}`,
  timeline: (rovId: number) => request<TimelineEntry[]>("GET", `/rovs/${rovId}/timeline`),

  materials: () => request<Material[]>("GET", "/materials"),
  createMaterial: (body: MaterialIn) => request<Material>("POST", "/materials", body),
  updateMaterial: (id: number, body: MaterialIn) => request<Material>("PUT", `/materials/${id}`, body),
  deleteMaterial: (id: number) => request<void>("DELETE", `/materials/${id}`),
  catalog: () => request<CatalogItem[]>("GET", "/catalog"),
  updateCatalogItem: (id: number, body: CatalogItemIn) =>
    request<CatalogItem>("PUT", `/catalog/${id}`, body),
  deleteCatalogItem: (id: number) => request<void>("DELETE", `/catalog/${id}`),
  catalogFromComponent: (configId: number, componentId: number, name?: string) =>
    request<CatalogItem>("POST", "/catalog/from-component", {
      configuration_id: configId,
      component_id: componentId,
      name: name || null,
    }),
  componentFromCatalog: (
    configId: number,
    body: { catalog_item_id: number; cg_m: Vec3; quantity: number; name?: string | null },
  ) => request<Component>("POST", `/configurations/${configId}/components/from-catalog`, body),
  componentFromMaterial: (configId: number, body: S["MaterialComponentIn"]) =>
    request<Component>("POST", `/configurations/${configId}/components/from-material`, body),
  copyComponents: (configId: number, sourceConfigId: number, componentIds: number[]) =>
    request<Component[]>("POST", `/configurations/${configId}/components/copy`, {
      source_configuration_id: sourceConfigId,
      component_ids: componentIds,
    }),
  waterDensity: (p: {
    salinity: number;
    temperature_c: number;
    depth_m?: number;
    latitude?: number | null;
    longitude?: number | null;
  }) => request<WaterDensity>("GET", `/water-density${query(p)}`),

  measurementPlan: (configId: number, water: WaterChoice, depthM = 0, maxSteps = 12) =>
    request<MeasurementPlan>(
      "GET",
      `/configurations/${configId}/measurement-plan${query({ ...waterParams(water), depth_m: depthM || null, max_steps: maxSteps })}`,
    ),
  workshopPreview: (configId: number, entries: WorkshopEntry[], water: WaterChoice, depthM = 0) =>
    request<WorkshopPreview>(
      "POST",
      `/configurations/${configId}/workshop/preview${query({ ...waterParams(water), depth_m: depthM || null })}`,
      { entries },
    ),
  applyWorkshop: (configId: number, body: { name: string; notes: string; entries: WorkshopEntry[] }) =>
    request<Configuration>("POST", `/configurations/${configId}/workshop`, body),

  questions: () => request<Question[]>("GET", "/questions"),
  createQuestion: (body: S["QuestionIn"]) => request<Question>("POST", "/questions", body),
  updateQuestion: (id: number, body: S["QuestionPatch"]) => request<Question>("PATCH", `/questions/${id}`, body),
  deleteQuestion: (id: number) => request<void>("DELETE", `/questions/${id}`),
  answerQuestion: (id: number, text: string) => request<Question>("POST", `/questions/${id}/answers`, { text }),
  questionsMarkdownUrl: "/api/v1/questions.md",

  backupStatus: () => request<S["BackupStatus"]>("GET", "/admin/backups"),
  backupNow: () => request<S["BackupOut"]>("POST", "/admin/backups"),
  backupDownloadUrl: (name: string) => `/api/v1/admin/backups/${encodeURIComponent(name)}/download`,
  exportZipUrl: "/api/v1/admin/backups/export.zip",
  uploadBackup: (file: File, onProgress: (fraction: number) => void) => {
    const form = new FormData();
    form.append("file", file);
    return uploadWithProgress<S["UploadOut"]>("/admin/backups/upload", form, onProgress);
  },
  restoreBackup: (name: string) =>
    request<S["RestoreOut"]>("POST", `/admin/backups/${encodeURIComponent(name)}/restore`, { confirm: name }),
};
