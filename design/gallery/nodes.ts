import type { TileNode } from '../../web/src/design'

const runs = (...seconds: number[]) => seconds.map((duration_s, i) => ({ at: `2026-01-0${i + 1}T06:00:00Z`, state: 'success', duration_s }))
export const node = (name: string, stage: TileNode['stage'], more: Partial<TileNode> = {}): TileNode => ({
  id: name, name, stage, kind: 'model', status: 'ok', sensitivity_inherited: 'internal', tests_run: 5, history: runs(5, 6, 5, 7, 6, 8, 7), ...more,
})
const source = (name: string, more: Partial<TileNode> = {}) => node(name, 'source', { kind: 'database', tests_run: 0, history: undefined, ...more })
const delivery = (name: string, more: Partial<TileNode> = {}) => node(name, 'output', { kind: 'dashboard', tests_run: 0, history: undefined, ...more })

/** One tile per state a graph can hold, with the awkward ones: no tests, many tests, one run, very long names. */
export const STATES: TileNode[] = [
  source('shop postgres'), source('till export', { kind: 'unknown', status: 'unknown' }), source('stripe api', { kind: 'saas', status: 'stale' }),
  node('orders', 'raw', { kind: 'table' }), node('stg_orders', 'staging', { materialized: 'view' }),
  node('stg_payments', 'staging', { status: 'failed', tests_run: 9, tests_failed: 2 }), node('int_orders_paid', 'intermediate', { status: 'blocked' }),
  node('one_failure_in_forty_tests', 'intermediate', { status: 'failed', tests_run: 40, tests_failed: 1 }), node('customer_identity', 'intermediate', { sensitivity_inherited: 'secret', materialized: 'snapshot' }),
  node('fct_revenue', 'mart', { materialized: 'incremental' }), node('dim_customer_with_a_name_that_never_seems_to_end_daily_history', 'mart', { status: 'stale', sensitivity_inherited: 'confidential' }),
  node('no_tests_one_run', 'mart', { tests_run: 0, history: runs(4) }), delivery('Revenue board', { tool: 'superset' }), delivery('partner-drop/orders.parquet', { kind: 'file_delivery', status: 'blocked' }), delivery('Churn model', { kind: 'ml' }),
]

/** A small platform with one failure: [table, column across the stage]. */
export const PLATFORM: [TileNode, number][] = [
  [source('shop postgres'), -1.5], [source('stripe api', { kind: 'saas' }), -0.5], [source('hubspot', { kind: 'saas' }), 0.5], [source('site events', { kind: 'stream' }), 1.5],
  [node('raw_orders', 'raw', { kind: 'table' }), -1.5], [node('raw_payments', 'raw', { kind: 'table' }), -0.5], [node('raw_contacts', 'raw', { kind: 'table', sensitivity_inherited: 'confidential' }), 0.5], [node('raw_events', 'raw', { kind: 'table', status: 'stale' }), 1.5],
  [node('stg_orders', 'staging', { materialized: 'view' }), -1.5], [node('stg_payments', 'staging', { materialized: 'view', status: 'failed', tests_run: 9, tests_failed: 2 }), -0.5], [node('stg_contacts', 'staging', { materialized: 'view', sensitivity_inherited: 'confidential' }), 0.5], [node('stg_events', 'staging', { materialized: 'view' }), 1.5],
  [node('int_orders_paid', 'intermediate', { status: 'blocked' }), -1], [node('int_customers', 'intermediate', { materialized: 'snapshot', sensitivity_inherited: 'confidential' }), 0.4], [node('int_sessions', 'intermediate', { materialized: 'incremental' }), 1.5],
  [node('fct_revenue', 'mart', { status: 'blocked' }), -1], [node('fct_engagement', 'mart', { materialized: 'incremental' }), 1],
  [delivery('Revenue board', { tool: 'superset', status: 'blocked' }), -1], [delivery('Churn model', { kind: 'ml' }), 0.4], [delivery('Usage board'), 1.5],
]
export const LINKS: [string, string, number][] = [
  ['shop postgres', 'raw_orders', 4e6], ['stripe api', 'raw_payments', 3e6], ['hubspot', 'raw_contacts', 2e5], ['site events', 'raw_events', 4e7],
  ['raw_orders', 'stg_orders', 4e6], ['raw_payments', 'stg_payments', 3e6], ['raw_contacts', 'stg_contacts', 2e5], ['raw_events', 'stg_events', 4e7],
  ['stg_orders', 'int_orders_paid', 4e6], ['stg_payments', 'int_orders_paid', 3e6], ['stg_contacts', 'int_customers', 2e5], ['stg_events', 'int_sessions', 5e6],
  ['int_orders_paid', 'fct_revenue', 3e6], ['int_customers', 'fct_engagement', 2e5], ['int_sessions', 'fct_engagement', 5e6],
  ['fct_revenue', 'Revenue board', 9e4], ['fct_engagement', 'Churn model', 2e5], ['fct_engagement', 'Usage board', 2e5],
]
