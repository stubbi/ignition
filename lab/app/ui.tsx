"use client";
import { useEffect, useRef, useState, ReactNode } from "react";
import { X, Copy, Check, ChevronRight, BookOpen, Search } from "lucide-react";
import {
  Problem,
  problems,
  systems,
  find,
  statusLabel,
  downstream,
  stats,
  original,
} from "../lib/atlas";
import { lab, materials } from "../lib/journal";
export const date = (n = stats.generated) =>
  new Date(n * 1000).toISOString().slice(0, 10);
export const nav = (s: string) => {
  location.hash = s;
};
export const label = (n: number, s = "problem") =>
  n + " " + s + (n === 1 ? "" : "s");
export function Logo() {
  return (
    <a className="brand" href="#overview">
      <img src="/favicon.svg" alt="" width={38} height={38} />
      ignition<span>.cafe</span>
    </a>
  );
}
export function CopyText({
  value,
  title = "Copy prompt",
  className = "btn secondary",
}: {
  value: string;
  title?: string;
  className?: string;
}) {
  const [state, set] = useState(0);
  return (
    <>
      <button
        type="button"
        className={className}
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(value);
            set(1);
            setTimeout(() => set(0), 2000);
          } catch {
            set(2);
          }
        }}
      >
        {state === 1 ? <Check /> : <Copy />}
        {state === 1 ? "Copied" : title}
      </button>
      {state === 2 && (
        <textarea
          readOnly
          autoFocus
          onFocus={(e) => e.currentTarget.select()}
          value={value}
          aria-label="Select and copy"
        />
      )}
    </>
  );
}
export function Modal({
  title,
  close,
  children,
  wide = false,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current!;
    el.showModal();
    el.querySelector<HTMLInputElement>('input[type="search"]')?.focus();
    document.body.style.overflow = "hidden";
    return () => {
      el.close();
      document.body.style.overflow = "";
    };
  }, []);
  return (
    <dialog
      ref={ref}
      className={wide ? "wide" : ""}
      onCancel={close}
      aria-label={title}
      onClick={(e) => {
        if (e.target === ref.current) close();
      }}
    >
      <div className="inside">
        <div className="heading">
          <h2>{title}</h2>
          <button className="icon" aria-label="Close dialog" onClick={close}>
            <X />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}
export function Status({ p }: { p: Problem }) {
  return (
    <span className={"status " + p.status}>
      <i />
      {statusLabel(p.status)}
    </span>
  );
}
const nodes = lab.discovery?.roadmap.nodes;
const candidates = nodes?.filter((n) => n.origin) || [];
export const workingNode = (id: string) => nodes?.find((n) => n.id === id);
export const workingUsers = (id: string) =>
  nodes?.filter((n) => n.inputs.includes(id)) || downstream(id);

export function SmallLink({ id }: { id: string }) {
  const p = workingNode(id) || find(id);
  if (!p) return null;
  return (
    <a
      href={
        "origin" in p && p.origin
          ? "#discovery/" + p.origin
          : "#problem/" + p.id
      }
      className="smalllink"
    >
      <span className="code">{p.id}</span>
      {p.short}
      <ChevronRight />
    </a>
  );
}
export function ProblemRows({ items }: { items: Problem[] }) {
  return (
    <div className="rows">
      {items.map((p) => (
        <a key={p.id} className="problemrow" href={"#problem/" + p.id}>
          <span className="id">{p.id}</span>
          <div>
            <h3>{p.short}</h3>
            <p>{p.question}</p>
          </div>
          <Status p={p} />
          <ChevronRight />
        </a>
      ))}
      {!items.length && (
        <p className="empty">
          No problems match. Try a different phrase or system.
        </p>
      )}
    </div>
  );
}
export function ProblemTable({
  initial = -1,
  searchOnly = false,
}: {
  initial?: number;
  searchOnly?: boolean;
}) {
  const [q, set] = useState(""),
    [group, choose] = useState(initial),
    [state, setState] = useState("");
  const query = q.toLowerCase().trim();
  const newNodes =
    group === -1 && (!state || state === "proposal")
      ? candidates.filter((n) =>
          [n.id, n.short, n.gate].join(" ").toLowerCase().includes(query),
        )
      : [];
  const hits =
    searchOnly && query
      ? [
          ...(lab.discovery?.studies || []).map((s) => ({
            title: s.title,
            url: "#discovery/" + s.id,
            kind: "experiment",
            scope: s.question + " " + s.focus + " " + s.consumer,
          })),
          ...lab.notes.map((n) => ({
            title: n.title,
            url: "#note/" + n.id,
            kind: n.kind,
            scope: n.problem + " " + n.agent + " " + n.claim,
          })),
          ...materials.map((m) => ({
            title: m.title,
            url: m.url,
            kind: m.kind,
            scope: m.source + " " + m.summary,
          })),
        ]
          .filter((x) =>
            (x.title + " " + x.scope).toLowerCase().includes(query),
          )
          .slice(0, 8)
      : [];
  const items = problems.filter(
    (p) =>
      (group === -1 || group === p.system) &&
      (state === "" || state === p.status) &&
      [
        p.title,
        p.question,
        p.id,
        p.short,
        p.why,
        p.task,
        systems[p.system].name,
      ]
        .join(" ")
        .toLowerCase()
        .includes(q.toLowerCase().trim()),
  );
  return (
    <>
      <div className="filters">
        <label className="search">
          <Search />
          <input
            autoFocus={searchOnly}
            type="search"
            placeholder={
              searchOnly
                ? "Search problems, records and papers"
                : "Search problems"
            }
            aria-label="Search problems"
            value={q}
            onChange={(e) => set(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && items.length)
                nav("problem/" + items[0].id);
              else if (e.key === "Enter" && newNodes.length)
                nav("discovery/" + newNodes[0].origin);
            }}
          />
        </label>
        {!searchOnly && (
          <>
            <select
              aria-label="System"
              value={group}
              onChange={(e) => choose(Number(e.target.value))}
            >
              <option value={-1}>All systems</option>
              {systems.map((s, i) => (
                <option key={i} value={i}>
                  {s.name}
                </option>
              ))}
            </select>
            <select
              aria-label="Problem status"
              value={state}
              onChange={(e) => setState(e.target.value)}
            >
              <option value="">All statuses</option>
              {["live", "draft", "released", "proposal"].map((s) => (
                <option key={s} value={s}>
                  {statusLabel(s)}
                </option>
              ))}
            </select>
          </>
        )}
      </div>
      {!searchOnly && (
        <div className="inline spread small">
          <span>
            {label(items.length + newNodes.length)}
            {group >= 0 ? " · " + systems[group].desc : ""}
          </span>
          {(group !== -1 || q || state) && (
            <button
              onClick={() => {
                choose(-1);
                set("");
                setState("");
              }}
            >
              Clear filters
            </button>
          )}
        </div>
      )}
      {!!newNodes.length && (
        <div className="panel stack">
          <span className="meta">Agent-proposed prerequisites</span>
          {newNodes.map((n) => (
            <SmallLink id={n.id} key={n.id} />
          ))}
        </div>
      )}
      {(items.length > 0 || (!hits.length && !newNodes.length)) && (
        <ProblemRows items={items} />
      )}
      {hits.length > 0 && (
        <div className="stack">
          <h3>Research matches</h3>
          {hits.map((m) => (
            <a key={m.url} href={m.url} className="smalllink">
              <span className="code">{m.kind}</span>
              {m.title}
              <ChevronRight />
            </a>
          ))}
        </div>
      )}
    </>
  );
}
export function Dependencies() {
  const [active, set] = useState("P4");
  const p = workingNode(active) || find(active);
  return (
    <div className="panel deps">
      <div>
        <span className="meta">Choose a problem</span>
        <div className="cloud">
          {systems
            .slice(0, 6)
            .flatMap((s) => s.ids)
            .concat(candidates.map((n) => n.id))
            .map((id) => (
              <button
                key={id}
                onClick={() => set(id)}
                className={active === id ? "on" : ""}
                aria-pressed={id === active}
                title={workingNode(id)?.short || find(id).short}
              >
                {id}
              </button>
            ))}
        </div>
      </div>
      <div className="depgrid">
        <div>
          <h4>Requires</h4>
          {p.inputs.map((id) => (
            <SmallLink id={id} key={id} />
          ))}
          {!p.inputs.length && <p>Initial requirements</p>}
        </div>
        <div>
          <h4>Produces</h4>
          <SmallLink id={p.id} />
          <p>
            {"gate" in p && p.gate && !find(active)
              ? p.gate
              : find(active)?.output}
          </p>
        </div>
        <div>
          <h4>Feeds into</h4>
          {workingUsers(p.id).map((t) => (
            <SmallLink id={t.id} key={t.id} />
          ))}
          {!workingUsers(p.id).length && (
            <p>Decision on commercial replication</p>
          )}
        </div>
      </div>
      <p className="small">
        P1–P12 come from{" "}
        <a
          className="link"
          href={original + "/problems"}
          target="_blank"
          rel="noreferrer"
        >
          Ignition
        </a>
        . G0–G6, E1–E8 and their connections are proposals for the route from
        simulation to operation.
      </p>
    </div>
  );
}
export function Refs({ refs }: { refs: string[][] }) {
  return (
    <div className="refs">
      {refs.map(([name, url]) => (
        <a
          className="inline"
          key={url}
          href={url}
          target="_blank"
          rel="noreferrer"
        >
          <BookOpen />
          {name}
        </a>
      ))}
    </div>
  );
}
export function Download({
  name,
  data,
  children,
}: {
  name: string;
  data: unknown;
  children: ReactNode;
}) {
  return (
    <a
      className="btn secondary"
      href={
        "data:application/json;charset=utf-8," +
        encodeURIComponent(JSON.stringify(data, null, 2))
      }
      download={name + ".json"}
    >
      {children}
    </a>
  );
}
