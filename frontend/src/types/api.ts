/**
 * RECOVERX — TypeScript types matching backend Pydantic schemas.
 * All routes use the /api/v1/ prefix.
 */

export type ItemStatus = 'PASS' | 'FAIL' | 'UNKNOWN' | 'NOT_TESTED' | 'UNSUPPORTED' | 'ERROR'
export type TaskStatus = 'PENDING' | 'RUNNING' | 'COMPLETE' | 'PARTIAL' | 'ERROR'

// ── Health ────────────────────────────────────────────────────────────────────
export interface HealthResponse {
  status: string
  version: string
}

// ── Sources ───────────────────────────────────────────────────────────────────
export interface Source {
  id: string
  name: string
  provider: string
  root_path: string
  enabled: boolean
  last_scan_at: string | null
  created_at: string
  updated_at: string
  capabilities: string[]
}

export interface SourceCreate {
  name: string
  root_path: string
}

export interface GDriveSourceCreate {
  name: string
  folder_id?: string | null
}

export interface GDriveConnectionStatus {
  provider: 'gdrive'
  configured: boolean
  status: 'not_configured' | 'disconnected' | 'connected' | 'token_expired'
  account_email: string | null
  scopes: string[]
  expires_at: string | null
  token_storage_backend: string
  error_detail?: string | null
}

export interface GDriveOAuthStartResponse {
  authorization_url: string
}

export interface GDriveDisconnectResponse {
  status: string
  revoked: boolean
}

export interface SourceUpdate {
  name?: string
  enabled?: boolean
}

export interface ScanTaskResponse {
  task_id: string
  scan_id: string
  status: TaskStatus
}

export interface Scan {
  id: string
  source_id: string
  status: string
  started_at: string
  finished_at: string | null
  item_count: number
  error_detail: string | null
}

// ── BackupItems ───────────────────────────────────────────────────────────────
export interface BackupItem {
  id: string
  source_id: string
  scan_id: string
  item_id: string
  relative_path: string
  size_bytes: number
  modified_at: string
  version_id: string | null
  content_available: boolean
}

export interface BackupItemListResponse {
  total: number
  page: number
  per_page: number
  pages: number
  scan_id?: string | null
  items: BackupItem[]
}

export interface FreshnessSummary {
  source_id: string
  scan_id: string | null
  last_scan_at: string | null
  scan_age_seconds: number | null
  total_items: number
  newest_item_modified_at: string | null
  oldest_item_modified_at: string | null
  newest_item_age_seconds: number | null
  stale_threshold_days: number
  stale_item_count: number
  disclaimer: string
}

// ── Overview ──────────────────────────────────────────────────────────────────
export interface OverviewStats {
  total_sources: number
  enabled_sources: number
  total_inventoried_files: number
  total_manifests: number
  total_drills: number
  total_reports: number
  total_pass: number
  total_fail: number
  total_unknown: number
  total_error: number
  total_bytes_verified: number
  files_needing_attention: number
  latest_drill_id: string | null
  latest_drill_status: string | null
  latest_drill_at: string | null
}

// ── Manifests ─────────────────────────────────────────────────────────────────
export interface Manifest {
  id: string
  source_id: string
  name: string
  file_path: string
  self_digest: string
  created_at: string
  entry_count: number
}

export interface ManifestCreate {
  source_id: string
  scan_id: string
  name: string
}

export interface ManifestEntryInput {
  relative_path: string
  size_bytes: number
  modified_at: string
  sha256?: string | null
}

export interface ManifestImport {
  source_id: string
  name: string
  file_path?: string
  entries?: ManifestEntryInput[]
}

// ── Coverage ──────────────────────────────────────────────────────────────────
export interface CoverageItemResult {
  relative_path: string
  status: 'PRESENT' | 'MISSING' | 'METADATA_DIFFER' | 'EXTRA'
  backup_size_bytes: number | null
  manifest_size_bytes: number | null
  backup_modified_at: string | null
  manifest_modified_at: string | null
}

export interface CoverageCheckRequest {
  source_id: string
  manifest_id: string
}

export interface CoverageCheckResponse {
  source_id: string
  manifest_id: string
  total_in_manifest: number
  present: number
  missing: number
  metadata_differ: number
  extra_in_backup: number
  items: CoverageItemResult[]
}

// ── Drills ────────────────────────────────────────────────────────────────────
export interface DrillCreate {
  source_id: string
  scan_id: string
  item_ids: string[]
  manifest_id?: string
}

export interface DrillItem {
  id: string
  drill_id: string
  backup_item_id: string
  relative_path: string
  status: ItemStatus
  restored_path: string | null
  source_hash: string | null
  restored_hash: string | null
  size_bytes: number | null
  error_detail: string | null
}

export interface Drill {
  id: string
  source_id: string
  scan_id: string | null
  manifest_id: string | null
  status: TaskStatus
  test_dir: string
  started_at: string
  finished_at: string | null
  total_files: number
  pass_count: number
  fail_count: number
  unknown_count: number
  error_count: number
  not_tested_count: number
  unsupported_count?: number
  bytes_restored: number
  error_detail: string | null
  elapsed_seconds?: number | null
  drill_items: DrillItem[]
}

export interface DrillListResponse {
  total: number
  page: number
  per_page: number
  pages: number
  drills: Drill[]
}

export interface DrillStartResponse {
  drill_id: string
  status: TaskStatus
  test_dir: string
}

export interface DrillCleanupResponse {
  deleted_paths: string[]
  freed_bytes: number
}

// ── Reports ───────────────────────────────────────────────────────────────────
export interface Report {
  id: string
  drill_id: string
  created_at: string
  json_path: string | null
  csv_path: string | null
}

export interface ReportListResponse {
  total: number
  page: number
  per_page: number
  pages: number
  reports: Report[]
}

// ── Audit ─────────────────────────────────────────────────────────────────────
export interface AuditEvent {
  id: string
  event_type: string
  source_id: string | null
  drill_id: string | null
  description: string
  created_at: string
}

export interface AuditListResponse {
  total: number
  page: number
  per_page: number
  pages: number
  events: AuditEvent[]
}

export interface DemoResetResponse {
  source_id: string
  manifest_id: string
  demo_dir: string
  manifest_path: string
  entry_count: number
}

export interface DemoRunResponse {
  source_id: string
  scan_id: string
  manifest_id: string
  drill_id: string
  coverage: CoverageCheckResponse
}

// ── API Error ─────────────────────────────────────────────────────────────────
export interface ApiError {
  error: string
  detail: string | unknown[]
  status_code: number
}
