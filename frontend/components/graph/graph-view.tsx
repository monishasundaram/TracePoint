'use client';

import '@xyflow/react/dist/style.css';
import { Background, Controls, MiniMap, ReactFlow, type Edge, type Node } from '@xyflow/react';
import { useMemo, useState } from 'react';
import { useParams } from 'next/navigation';
import { Network, RefreshCw } from 'lucide-react';
import { apiRequest, ApiError } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { useApiQuery } from '@/lib/queries';
import type { GraphResponse } from '@/types/api';
import { ApiErrorView, PageHeader, ResourceData } from '@/components/ui/resource-page';

function graphNodeId(node: Record<string, unknown>) { return String(node.id ?? `${node.node_type}:${node.record_id ?? ''}`); }
export function GraphView(){const {investigationId}=useParams<{investigationId:string}>();const id=encodeURIComponent(investigationId);const {token}=useAuth();const query=useApiQuery<GraphResponse>(`/investigations/${id}/graph`);const [actionError,setActionError]=useState('');const [correlation,setCorrelation]=useState<unknown>(null);const [busy,setBusy]=useState(false);
 const nodes=useMemo<Node[]>(()=>((query.data?.nodes??[]) as unknown as Record<string,unknown>[]).map((item,index)=>{const type=String(item.node_type??item.type??'record');const inferred=type==='entity';return {id:graphNodeId(item),position:{x:120+(index%4)*250,y:80+Math.floor(index/4)*170},data:{label:String(item.label??item.display_id??item.id??type)},style:{background:'#101522',border:`1px solid ${inferred?'#f59e0b':'#456ff0'}`,borderRadius:12,color:'#f5f7fa',padding:'10px 14px',width:190,fontSize:12,boxShadow:'0 6px 20px #0005'}};}),[query.data]);
 const edges=useMemo<Edge[]>(()=>((query.data?.edges??[]) as unknown as Record<string,unknown>[]).map((item,index)=>{const basis=String(item.basis??'verified');return {id:String(item.id??`edge-${index}`),source:String(item.source??''),target:String(item.target??''),label:String(item.relation_type??''),animated:false,style:{stroke:basis==='inferred'?'#f59e0b':basis==='manual'?'#dce2ee':'#456ff0',strokeWidth:1.5,...(basis==='inferred'?{strokeDasharray:'6 4'}:{})},labelStyle:{fill:'#aab2c1',fontSize:10}};}),[query.data]);
 async function runCorrelation(){setBusy(true);setActionError('');try{const data=await apiRequest(`/investigations/${id}/graph/correlate`,{method:'POST',token});setCorrelation(data);await query.refetch();}catch(e){setActionError(e instanceof ApiError?e.message:'Correlation request failed.');}finally{setBusy(false);}}
 return <><PageHeader title="Relationship graph" subtitle="Graph nodes and edges are loaded from investigation records. Inferred relationships are dashed and are not proof." eyebrow="Graph analysis" actions={<button className="button button-primary" onClick={runCorrelation} disabled={busy}><RefreshCw/>{busy?'Running…':'Run correlation'}</button>}/>
  <div className="notice notice-warning" style={{marginBottom:16}}>INFERRED — not proof. Shared attributes and time proximity are heuristic relationships. Review and accept/reject actions are recorded by the API.</div>
  {actionError&&<div style={{marginBottom:16}}><ApiErrorView error={new Error(actionError)}/></div>}{query.error&&<div style={{marginBottom:16}}><ApiErrorView error={query.error}/></div>}{query.isPending&&<div className="loading" role="status">Loading graph…</div>}
  {query.data&&<section className="panel"><div className="panel-heading"><div><h2>Investigation graph</h2><p className="panel-description">{nodes.length} records · {edges.length} relationships</p></div><Network color="var(--accent)"/></div>{nodes.length? <div className="graph-shell"><ReactFlow nodes={nodes} edges={edges} fitView fitViewOptions={{padding:.2}} nodesDraggable nodesConnectable={false} elementsSelectable><Background gap={20} size={1}/><Controls/><MiniMap nodeColor={(node)=>String(node.style?.borderColor||'#456ff0')} maskColor="#080a0faa"/></ReactFlow></div>:<div className="empty-state"><div><strong>No graph records</strong>The API returned an empty graph for this investigation.</div></div>}<div className="graph-legend section-spacer"><span><i className="legend-dot"/>Verified</span><span><i className="legend-dot inferred"/>Inferred — dashed</span><span><i className="legend-dot manual"/>Manual</span></div></section>}
  {correlation!==null&&<section className="panel section-spacer"><div className="panel-heading"><div><h2>Correlation result</h2><p className="panel-description">New proposals returned by the backend</p></div></div><ResourceData data={correlation}/></section>}
 </>;
}
