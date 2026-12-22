import {
  Archive, Bell, Bot, Braces, Camera, ChartColumn, CircleHelp, Cloud, Database, Eye, FileText, Globe, Layers, type LucideIcon, Radio, Sprout, Table2, Webhook,
} from 'lucide-react'
import {
  siApachekafka, siApachesuperset, siDatabricks, siDuckdb, siGoogleads, siGooglebigquery, siGooglesheets, siGrafana, siHubspot, siLooker, siMetabase, siMongodb, siMysql, siPostgresql, siShopify, siSnowflake, siStripe, siYoutube, siZendesk,
} from 'simple-icons'

export interface IconSource {
  name: string
  stage: string
  kind: string
  materialized?: string
  tool?: string
}

// Brand marks come from simple-icons (CC0). Brands it leaves out, such as Power BI and Salesforce, get a drawn icon.
const BRAND: Record<string, { path: string }> = {
  google_ads: siGoogleads, bigquery: siGooglebigquery, databricks: siDatabricks, duckdb: siDuckdb, google_sheets: siGooglesheets, grafana: siGrafana,
  hubspot: siHubspot, kafka: siApachekafka, looker: siLooker, metabase: siMetabase, mongodb: siMongodb, mysql: siMysql, postgres: siPostgresql, postgresql: siPostgresql,
  shopify: siShopify, snowflake: siSnowflake, stripe: siStripe, superset: siApachesuperset, youtube: siYoutube, zendesk: siZendesk, zendesk_support: siZendesk,
}

const MADE_AS: Record<string, LucideIcon> = { view: Eye, incremental: Layers, snapshot: Camera, seed: Sprout, ephemeral: Eye }

const KIND: Record<string, LucideIcon> = {
  api: Braces, app: Bot, application: Bot, automation: Bot, ml: Bot, bucket: Archive, dashboard: ChartColumn, database: Database, warehouse: Database,
  dataset: Table2, external_system: Globe, website: Globe, file_delivery: FileText, files: FileText, notification: Bell, saas: Cloud, snapshot: Camera, seed: Sprout,
  stream: Radio, unknown: CircleHelp, webhook: Webhook,
}

const brandOf = ({ name, tool, stage }: IconSource) => {
  if (tool) return BRAND[tool]
  // Only a source's name says which system it is; a table called stripe_fees is still a table.
  return stage === 'source' ? name.toLowerCase().split(/[^a-z_]+/).map((word) => BRAND[word]).find(Boolean) : undefined
}

/** The picture on a tile: the brand when it is known, else what kind of thing it is. Drawn in a 24 by 24 box. */
export function Icon({ node }: { node: IconSource }) {
  const brand = brandOf(node)
  if (brand) return <path className="brand" d={brand.path} />
  const Drawn = KIND[node.kind] ?? MADE_AS[node.materialized ?? ''] ?? Table2
  return <Drawn className="drawn" width={24} height={24} strokeWidth={1.9} />
}
