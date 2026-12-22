import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  Background, BaseEdge, Controls, MarkerType, MiniMap, ReactFlow,
  useInternalNode, useNodesState,
} from '@xyflow/react';
import { forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY } from 'd3-force';
import '@xyflow/react/dist/style.css';
import './ontology.css';

const nodeId = (term) => term.id || term.uri;
const diameter = 106;
const radius = diameter / 2;
const name = (term) => term.label || term.uri.split(/[#/]/).filter(Boolean).at(-1) || term.uri;

function layout(terms, relationships) {
  const positions = terms.map((term) => ({ id: nodeId(term) }));
  const links = [...new Map(relationships
    .filter(({ source, target }) => source !== target)
    .map(({ source, target }) => [
      JSON.stringify([source, target].sort()), { source, target },
    ])).values()];

  forceSimulation(positions)
    .force('link', forceLink(links).id(({ id }) => id).distance(225))
    .force('charge', forceManyBody().strength(-420))
    .force('collision', forceCollide(radius + 32).iterations(3))
    .force('centerX', forceX().strength(0.05))
    .force('centerY', forceY().strength(0.05))
    .stop()
    .tick(300);

  return terms.map((term, index) => ({
    id: nodeId(term),
    data: { label: <span className="ontology-node-label" title={name(term)}>{name(term)}</span> },
    draggable: true,
    className: term.missing ? 'ontology-unbound' : 'ontology-class',
    ariaLabel: `${name(term)}, ${term.kind}`,
    style: { width: diameter, height: diameter },
    position: { x: positions[index].x - radius, y: positions[index].y - radius },
  }));
}

function RelationshipEdge({ id, source, target, label, markerEnd, data }) {
  const from = useInternalNode(source);
  const to = useInternalNode(target);
  if (!from || !to) return null;
  const x = from.internals.positionAbsolute.x + radius;
  const y = from.internals.positionAbsolute.y + radius;
  const tx = to.internals.positionAbsolute.x + radius;
  const ty = to.internals.positionAbsolute.y + radius;

  if (source === target) {
    const offset = radius * 0.7;
    return <BaseEdge id={id} markerEnd={markerEnd} label={label} labelX={x}
      labelY={y - radius - 39 - data.loopOffset}
      path={`M ${x + offset} ${y - offset} C ${x + radius} ${y - radius - 58 - data.loopOffset}, ${x - radius} ${y - radius - 58 - data.loopOffset}, ${x - offset} ${y - offset}`} />;
  }

  const distance = Math.hypot(tx - x, ty - y) || 1;
  const dx = (tx - x) / distance;
  const dy = (ty - y) / distance;
  const startX = x + dx * radius;
  const startY = y + dy * radius;
  const endX = tx - dx * (radius + 3);
  const endY = ty - dy * (radius + 3);
  const bend = data.bend;
  const midX = (startX + endX) / 2;
  const midY = (startY + endY) / 2;
  return <BaseEdge id={id} markerEnd={markerEnd} label={label}
    labelX={midX - dy * bend / 2} labelY={midY + dx * bend / 2}
    path={`M ${startX} ${startY} Q ${midX - dy * bend} ${midY + dx * bend} ${endX} ${endY}`} />;
}

const edgeTypes = { relationship: RelationshipEdge };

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
        groups.set(id, { id, source, target, labels: [], type: 'relationship', markerEnd: { type: MarkerType.ArrowClosed, color: '#8e5547' } });
      }
      groups.get(id).labels.push(relationship);
    }
    return Array.from(groups.values()).flatMap(({ id, labels, ...edge }) => {
      const reverse = edge.source !== edge.target
        && groups.has(JSON.stringify([edge.target, edge.source]));
      return labels.map((relationship, index) => ({
        ...edge,
        id: JSON.stringify([id, relationship.uri]),
        label: name(relationship),
        data: {
          bend: 36 * (reverse ? index + 1 : index - (labels.length - 1) / 2),
          loopOffset: 24 * index,
        },
      }));
    });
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
      <ReactFlow nodes={nodes} edges={edges} edgeTypes={edgeTypes} colorMode="light" onNodesChange={onNodesChange}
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
