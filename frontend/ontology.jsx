import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  Background, Controls, MarkerType, MiniMap, Position, ReactFlow,
  useNodesState,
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
    const point = graph.node(nodeId(term));
    const index = point ? 0 : isolatedCount++;
    return {
      id: nodeId(term),
      data: { label: name(term) },
      draggable: false,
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

function Canvas({ terms, relationships, selectedId, onOpen }) {
  const [initialNodes] = useState(() => layout(terms, relationships).map((node) => ({
    ...node, selected: node.id === selectedId,
  })));
  const [nodes, , onNodesChange] = useNodesState(initialNodes);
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
  return (
    <div className="ontology-flow" aria-label="Interactive ontology graph" onKeyDownCapture={(event) => {
      const node = event.target.closest('.react-flow__node');
      if (node && (event.key === 'Enter' || event.key === ' ')) {
        event.preventDefault();
        event.stopPropagation();
        onOpen(node.dataset.id);
      }
    }}>
      <ReactFlow nodes={nodes} edges={edges} onNodesChange={onNodesChange}
        onNodeClick={(_, node) => onOpen(node.id)}
        nodesConnectable={false} edgesFocusable={false} edgesReconnectable={false} deleteKeyCode={null}
        fitView fitViewOptions={{ padding: 0.16, maxZoom: 1 }} minZoom={0.05} maxZoom={2}
        zoomOnScroll={false}>
        <Background gap={18} />
        <Controls showInteractive={false} />
        <MiniMap pannable zoomable style={{ width: 120, height: 82 }} />
      </ReactFlow>
    </div>
  );
}

function Explorer({ terms, relationships, contentUrl }) {
  const [path, setPath] = useState([]);
  const [query, setQuery] = useState('');
  const detailsHeading = useRef(null);
  const byId = useMemo(() => new Map(terms.map((term) => [nodeId(term), term])), [terms]);
  const selectedId = path.at(-1);
  useEffect(() => {
    if (selectedId) detailsHeading.current?.focus({ preventScroll: true });
  }, [selectedId]);
  const selected = byId.get(selectedId);
  const adjacent = selected ? relationships.filter(({ source, target }) =>
    source === selectedId || target === selectedId) : [];
  const nearbyIds = new Set([selectedId, ...adjacent.flatMap(({ source, target }) => [source, target])]);
  const visibleTerms = selected ? terms.filter((term) => nearbyIds.has(nodeId(term))) : terms;

  function openTerm(id, fromOverview = false) {
    if (!byId.has(id)) return;
    setPath((current) => {
      if (fromOverview) return [id];
      const index = current.indexOf(id);
      return index === -1 ? [...current, id] : current.slice(0, index + 1);
    });
    setQuery('');
  }

  const needle = query.trim().toLowerCase();
  const matches = needle ? terms.filter((term) =>
    `${name(term)} ${term.uri}`.toLowerCase().includes(needle)) : [];

  return <>
    <nav className="ontology-trail" aria-label="Graph navigation">
      <button type="button" className="secondary" aria-current={!selected ? 'page' : undefined}
        onClick={() => { setPath([]); setQuery(''); }}>All terms</button>
      {path.map((id, index) => <React.Fragment key={id}>
        <span aria-hidden="true">/</span>
        {index === path.length - 1 ? <span aria-current="page">{name(byId.get(id))}</span> :
          <button type="button" className="secondary" onClick={() => {
            setPath(path.slice(0, index + 1));
            setQuery('');
          }}>{name(byId.get(id))}</button>}
      </React.Fragment>)}
    </nav>
    <div className="ontology-toolbar">
      <label htmlFor="ontology-search">Find a term</label>
      <input id="ontology-search" type="search" value={query}
        placeholder="Search by name or IRI" onChange={(event) => setQuery(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'Enter' && matches.length) openTerm(nodeId(matches[0]), true);
          if (event.key === 'Escape') setQuery('');
        }} />
      <span>{visibleTerms.length} terms · {(selected ? adjacent : relationships).length} relationships</span>
    </div>
    {needle && <ul className="ontology-results" aria-label="Search results">
      {matches.map((term) => <li key={nodeId(term)}>
        <button type="button" className="secondary" onClick={() => openTerm(nodeId(term), true)} title={term.uri}>{name(term)}</button>
      </li>)}
      {!matches.length && <li>No matching terms.</li>}
    </ul>}
    <div className="ontology-workspace">
      <Canvas key={selectedId === undefined ? 'overview' : `term:${selectedId}`}
        terms={visibleTerms} relationships={selected ? adjacent : relationships}
        selectedId={selectedId} onOpen={openTerm} />
      <aside className="ontology-inspector" aria-label="Term details" aria-live="polite">
        {selected ? <>
          <p className="ontology-term-kind">{selected.kind}</p>
          <h3 ref={detailsHeading} tabIndex={-1}>{name(selected)}</h3>
          {selected.comment && <p>{selected.comment}</p>}
          <details><summary>Identifier</summary><code>{selected.uri}</code></details>
          {selected.missing && <p>Missing {selected.missing}.</p>}
          <h4>Relationships</h4>
          {adjacent.length ? <ul>{adjacent.map((relationship) => {
            const { source, target, uri } = relationship;
            const outgoing = source === selectedId;
            const neighbor = byId.get(outgoing ? target : source);
            return <li key={JSON.stringify([uri, source, target])}>
              <span>{outgoing ? 'Outgoing' : 'Incoming'} · {name(relationship)}</span>
              <button type="button" className="secondary" onClick={() => openTerm(nodeId(neighbor))}>
                {name(neighbor)}
              </button>
              <a href={`${contentUrl}?${new URLSearchParams({ predicate: uri, property: name(relationship) })}`}>
                View source evidence
              </a>
            </li>;
          })}</ul> : <p>This term has no declared relationships.</p>}
          {selected.missing && <a href={`${contentUrl}?${new URLSearchParams({
            predicate: selected.uri, property: name(selected),
          })}`}>View source evidence</a>}
        </> : <>
          <h3>Explore the ontology</h3>
          <p>Select a term to see its details and immediate neighbors.</p>
          {!relationships.length && <p>Edges appear when object properties declare a domain and range.</p>}
        </>}
      </aside>
    </div>
  </>;
}

const data = JSON.parse(document.getElementById('ontology-graph-data').textContent);
const mount = document.getElementById('ontology-explorer');
createRoot(mount).render(
  <Explorer terms={data.nodes} relationships={data.edges} contentUrl={mount.dataset.contentUrl} />,
);
