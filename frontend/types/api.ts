import type { components, paths } from './openapi';

export type GeneratedApiPaths = paths;
export type GeneratedApiComponents = components;
export type GeneratedApiSchemaName = keyof components['schemas'];
export type GeneratedApiSchema<Name extends GeneratedApiSchemaName> = components['schemas'][Name];

export interface User {
  id: string;
  email: string;
  display_name: string;
  roles: string[];
  is_active: boolean;
  created_at: string;
  last_login_at: string | null;
}

export interface TokenResponse {
  access_token: string;
  token_type: 'bearer';
  expires_in: number;
  user: User;
}

export interface PageResult<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface ApiErrorBody {
  error?: { code?: string; message?: string; details?: unknown; request_id?: string };
  detail?: string;
}

export interface GraphNode {
  id: string;
  record_id: string;
  node_type: string;
  display_id: string;
  label: string;
  attributes: Record<string, unknown>;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  relation_type?: string;
  basis?: 'verified' | 'inferred' | 'manual' | string;
  status?: string;
  rationale?: string;
}

export interface GraphResponse {
  nodes: GraphNode[];
  edges: GraphEdge[];
}
