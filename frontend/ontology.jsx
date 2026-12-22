import React, { useMemo, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  Background, Controls, MarkerType, MiniMap, Position, ReactFlow,
  ReactFlowProvider, useNodesState, useReactFlow,
} from '@xyflow/react';
import dagre from '@dagrejs/dagre';
import '@xyflow/react/dist/style.css';
import './ontology.css';

const nodeId = (term) => term.id || term.uri;
const nodeWidth = 172;
const nodeHeight = 60;
const name = (term) => term.label || term.uri.split(/[#/]/).filter(Boolean).at(-1) || term.uri;

function layout(terms, relationships) {
  const graph = new dagre.graphlib.Graph().setGraph({
    rankdir: 'LR', nodesep: 44, ranksep: 120, marginx: 16, marginy: 16,
  }).setDefaultEdgeLabel(() => ({}));
  const connected = new Set(relationships.flatMap(({ source, target }) => [source, target]));
  connected.forEach((id) => graph.setNode(id, { width: nodeWidth, height: nodeHeight }));
  relationships.forEach(({ source, target }) => graph.setEdge(source, target));
  if (connected.size) dagre.layout(graph);
  const columns = Math.min(5, Math.ceil(Math.sqrt(terms.length)));
  let isolatedCount = 0;
  return terms.map((term) => {
    const point = graph.node(term.uri);
    const index = point ? 0 : isolatedCount++;
    return {
      id: nodeId(term),
      data: { label: name(term), term },
      className: term.missing ? 'ontology-unbound' : 'ontology-class',
      ariaLabel: `${name(term)}, ${term.kind}`,
      style: { width: nodeWidth, height: nodeHeight },
      sourcePosition: Position.Right,
      targetPosition: Position.Left,
      position: point
        ? { x: point.x - nodeWidth / 2, y: point.y - nodeHeight / 2 }
        : { x: (index % columns) * 202, y: (graph.graph().height || 0) + Math.floor(index / columns) * 86 + 24 },
    };
  });
}

function Explorer({ terms, relationships }) {
  const initialNodes = useMemo(() => layout(terms, relationships), [terms, relationships]);
  const [nodes, setNodes, onNodesChange] = useNodesState(initialNodes);
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState(null);
  const { fitView } = useReactFlow();
  const byId = useMemo(() => new Map(terms.map((term) => [nodeId(term), term])), [terms]);
  const edges = useMemo(() => {
    const groups = new Map();
    for (const relationship of relationships) {
      const { source, target } = relationship;
      const id = JSON.stringify([source, target]);
      if (!groups.has(id)) {
        groups.set(id, { id, source, target, labels: [], type: 'smoothstep', markerEnd: { type: MarkerType.ArrowClosed } });
      }
      groups.get(id).labels.push(name(relationship));
    }
    return Array.from(groups.values(), ({ labels, ...edge }) => ({
      ...edge, label: labels.length > 1 ? `${labels.length} relationships` : labels[0],
    }));
  }, [relationships]);

  const focus = (id) => {
    setSelectedId(id);
    setNodes((current) => current.map((node) => ({ ...node, selected: node.id === id })));
    fitView({ nodes: [{ id }], maxZoom: 1.25, duration: 250 });
    setQuery('');
  };
  const needle = query.trim().toLowerCase();
  const matches = needle ? terms.filter((term) =>
    `${name(term)} ${term.uri}`.toLowerCase().includes(needle)) : [];
  const selected = byId.get(selectedId);
  const adjacent = selected ? relationships.filter(({ source, target }) =>
    source === selectedId || target === selectedId) : [];

  return <>
    <div className="ontology-toolbar">
      <label htmlFor="ontology-search">Find a term</label>
      <input id="ontology-search" type="search" value={query}
        placeholder="Search by name or IRI" onChange={(event) => setQuery(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'Enter' && matches.length) focus(nodeId(matches[0]));
          if (event.key === 'Escape') setQuery('');
        }} />
      <span>{terms.length} terms · {relationships.length} relationships</span>
    </div>
    {needle && <ul className="ontology-results" aria-label="Search results">
      {matches.map((term) => <li key={nodeId(term)}>
        <button type="button" className="secondary" onClick={() => focus(nodeId(term))} title={term.uri}>{name(term)}</button>
      </li>)}
      {!matches.length && <li>No matching terms.</li>}
    </ul>}
    <div className="ontology-flow" aria-label="Interactive ontology graph">
      <ReactFlow nodes={nodes} edges={edges} onNodesChange={onNodesChange}
        onSelectionChange={({ nodes: selection }) => setSelectedId(selection[0]?.id ?? null)}
        nodesConnectable={false} edgesFocusable={false} edgesReconnectable={false} deleteKeyCode={null}
        fitView fitViewOptions={{ padding: 0.16, maxZoom: 1 }} minZoom={0.05} maxZoom={2}
        zoomOnScroll={false}>
        <Background gap={18} />
        <Controls showInteractive={false} />
        <MiniMap pannable zoomable style={{ width: 120, height: 82 }} />
      </ReactFlow>
    </div>
    <div className="ontology-inspector" aria-live="polite">
      {selected ? <>
        <h3>{name(selected)}</h3>
        <p>{selected.kind} · <code>{selected.uri}</code></p>
        {selected.comment && <p>{selected.comment}</p>}
        {selected.missing && <p>Missing {selected.missing}.</p>}
        {adjacent.length > 0 && <ul>{adjacent.map((relationship) => {
          const { source, target, uri } = relationship;
          const outgoing = source === selectedId;
          const neighbor = byId.get(outgoing ? target : source);
          return <li key={JSON.stringify([uri, source, target])}>
            {outgoing ? '→' : '←'} {name(relationship)} ·{' '}
            <button type="button" className="secondary" onClick={() => focus(nodeId(neighbor))}>{name(neighbor)}</button>
          </li>;
        })}</ul>}
      </> : <p>Select a node to inspect its details and follow its relationships.</p>}
      {!relationships.length && <p>Edges appear when object properties declare a domain and range.</p>}
    </div>
  </>;
}

const data = JSON.parse(document.getElementById('ontology-graph-data').textContent);
createRoot(document.getElementById('ontology-explorer')).render(
  <ReactFlowProvider><Explorer terms={data.nodes} relationships={data.edges} /></ReactFlowProvider>,
);
