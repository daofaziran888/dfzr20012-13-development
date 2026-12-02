import { request } from './client'

export type ClausePair = {
  kind: 'changed' | 'moved' | 'unchanged' | 'added' | 'removed'
  kind_label: string
  old_number: number | null
  new_number: number | null
  old_title: string | null
  new_title: string | null
  old_text: string
  new_text: string
  old_body: string
  new_body: string
  move_note?: string
  semantics?: {
    semantic_tags: string[]
    risk_change: string
    review_points: string[]
  }
}

export type ReviewPoint = { point: string; checked: boolean }

export type Disposition = {
  key: string
  kind: string
  kind_label: string
  old_number: number | null
  new_number: number | null
  old_title: string | null
  new_title: string | null
  old_text: string
  new_text: string
  semantic_tags: string[]
  risk_change: string
  review_checklist: ReviewPoint[]
  resolution_status: string
  last_approval_id?: number | null
  last_approval_code?: string | null
  approval_result?: string | null
  approval_round: number
}

export type ExternalOpinionView = {
  id: number
  code: string
  law_firm: string
  issued_at: string
  opinion_text: string
  cited_clauses: string
  applicable_scope: string
  status: string
  pending_confirmation: boolean
  conflict_flag: boolean
  related_old_numbers: number[]
  applies_to: string
  not_new_clause: boolean
  scope_warning: string
}

export type DiffView = {
  compare_id: number
  base_contract: { id: number; name: string; code: string; version: string; party: string }
  compare_contract: { id: number; name: string; code: string; version: string; party: string }
  base_text: string
  compare_text: string
  pairs: ClausePair[]
  dispositions: Disposition[]
  stats: Record<string, number>
  external_opinions: ExternalOpinionView[]
  generated_at: string
}

async function readJson<T>(response: Response): Promise<T> {
  const payload = (await response.json()) as T & { ok?: boolean; message?: string }
  if (!response.ok || payload.ok === false) {
    throw new Error(payload.message ?? '接口请求失败')
  }
  return payload
}

export async function buildDiffView(baseId: number, compareId: number): Promise<DiffView> {
  const response = await request('/api/compare/clause-diff/views', {
    method: 'POST',
    body: JSON.stringify({ base_contract_id: baseId, compare_contract_id: compareId }),
  })
  const payload = await readJson<{ entry: DiffView }>(response)
  return payload.entry
}

export async function loadDiffViews(): Promise<{ compare_id: number }[]> {
  const response = await request('/api/compare/clause-diff/views')
  const payload = (await response.json()) as { items: { compare_id: number }[] }
  return payload.items
}

export async function loadDiffView(compareId: number): Promise<DiffView> {
  const response = await request(`/api/compare/clause-diff/views/${compareId}`)
  return (await response.json()) as DiffView
}

export async function traceEvidence(
  compareId: number,
  newNumber: number,
): Promise<Record<string, unknown>> {
  const response = await request(
    `/api/compare/clause-diff/views/${compareId}/evidence/${newNumber}`,
  )
  return (await response.json()) as Record<string, unknown>
}

export async function submitDispositionReview(
  compareId: number,
  dispositionKey: string,
  externalOpinionId: number | null,
  remark: string,
): Promise<{ ok: boolean; message: string; entry: Record<string, unknown> }> {
  const response = await request(
    `/api/compare/clause-diff/views/${compareId}/reviews`,
    {
      method: 'POST',
      body: JSON.stringify({
        disposition_key: dispositionKey,
        external_opinion_id: externalOpinionId,
        remark,
      }),
    },
  )
  return (await response.json()) as {
    ok: boolean
    message: string
    entry: Record<string, unknown>
  }
}

export async function confirmExternalOpinion(opinionId: number): Promise<{ ok: boolean; message: string }> {
  const response = await request('/api/compare/external-opinions/confirm', {
    method: 'POST',
    body: JSON.stringify({ opinion_id: opinionId }),
  })
  return (await response.json()) as { ok: boolean; message: string }
}
