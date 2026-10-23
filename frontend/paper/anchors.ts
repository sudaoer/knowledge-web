import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";

import type { Annotation, AnnotationTarget, Language, SourceIdentity, TargetField } from "./types";

interface Point { node: Node; offset: number }
interface Unit { value: string; start: Point; end: Point }
export interface Projection { element: HTMLElement; text: string; units: Unit[] }
export interface Region extends Projection {
  blockId: string;
  field: TargetField;
  language: Language;
  hash: string;
}
export type TargetResolution =
  | { status: "attached" | "relocated"; target: AnnotationTarget; region: Region }
  | { status: "orphaned"; target: AnnotationTarget; reason: string };

const ignoreSelector = "[data-anchor-ignore], [hidden], [aria-hidden='true'], button, input, textarea, select, script, style, .katex-mathml";
const boundaryTags = new Set(["P", "DIV", "LI", "BR", "TR", "TD", "TH", "H1", "H2", "H3", "H4", "H5", "H6", "PRE", "BLOCKQUOTE"]);

export function contentHash(text: string): string {
  return bytesToHex(sha256(new TextEncoder().encode(text)));
}

function around(node: Node, after: boolean): Point {
  const parent = node.parentNode;
  if (!parent) return { node, offset: after ? node.childNodes.length : 0 };
  return { node: parent, offset: Array.prototype.indexOf.call(parent.childNodes, node) + Number(after) };
}

/** 选择器 v1：空白合并、Unicode 码点计数、公式为不可拆分的 LaTeX 投影。 */
export function project(element: HTMLElement): Projection {
  const raw: Unit[] = [];
  const space = (node: Node, after: boolean): void => {
    const point = around(node, after);
    raw.push({ value: " ", start: point, end: point });
  };
  const walk = (node: Node): void => {
    if (node.nodeType === Node.TEXT_NODE) {
      let offset = 0;
      for (const value of node.textContent ?? "") {
        raw.push({ value: /\s/u.test(value) ? " " : value, start: { node, offset }, end: { node, offset: offset + value.length } });
        offset += value.length;
      }
      return;
    }
    if (!(node instanceof HTMLElement)) return;
    if (node.dataset.math !== undefined) {
      const value = `⟦${node.dataset.math.replace(/\s+/gu, " ").trim()}⟧`;
      for (const character of value) raw.push({ value: character, start: around(node, false), end: around(node, true) });
      return;
    }
    if (node.matches(ignoreSelector) || node.style.display === "none") return;
    const boundary = boundaryTags.has(node.tagName);
    if (boundary) space(node, false);
    for (const child of node.childNodes) walk(child);
    if (boundary) space(node, true);
  };
  for (const child of element.childNodes) walk(child);
  const units: Unit[] = [];
  for (const unit of raw) {
    if (unit.value === " " && (!units.length || units.at(-1)?.value === " ")) {
      if (units.length) units[units.length - 1].end = unit.end;
    } else units.push(unit);
  }
  if (units.at(-1)?.value === " ") units.pop();
  return { element, units, text: units.map((unit) => unit.value).join("") };
}

export function regionFromElement(element: HTMLElement): Region {
  const projection = project(element);
  return {
    ...projection,
    blockId: element.dataset.blockId ?? "",
    field: (element.dataset.field ?? "source") as TargetField,
    language: (element.dataset.language ?? "en") as Language,
    hash: contentHash(projection.text + (element.dataset.contentIdentity ? `\n${element.dataset.contentIdentity}` : "")),
  };
}

export function collectRegions(root: HTMLElement): Region[] {
  return [...root.querySelectorAll<HTMLElement>("[data-anchor-region]")].map(regionFromElement);
}

function compare(left: Point, right: Point): number {
  const a = document.createRange();
  a.setStart(left.node, left.offset);
  a.collapse(true);
  const b = document.createRange();
  b.setStart(right.node, right.offset);
  b.collapse(true);
  return a.compareBoundaryPoints(Range.START_TO_START, b);
}

export function makeTarget(region: Region, start: number, end: number, kind: "text" | "block" = "text"): AnnotationTarget {
  const points = [...region.text];
  return {
    selector_version: 1, kind, block_id: region.blockId, field: region.field, language: region.language,
    content_hash: region.hash, exact: points.slice(start, end).join(""),
    prefix: points.slice(Math.max(0, start - 40), start).join(""), suffix: points.slice(end, end + 40).join(""), start, end,
  };
}

function regionAt(node: Node): HTMLElement | null {
  return (node instanceof HTMLElement ? node : node.parentElement)?.closest<HTMLElement>("[data-anchor-region]") ?? null;
}

export function targetsFromRange(root: HTMLElement, range: Range): AnnotationTarget[] {
  if (range.collapsed || !root.contains(range.startContainer) || !root.contains(range.endContainer)) return [];
  const startRegion = regionAt(range.startContainer);
  const endRegion = regionAt(range.endContainer);
  if (!startRegion || !endRegion) return [];
  if (startRegion.dataset.language !== endRegion.dataset.language) throw new Error("请在同一种语言中选择文字；跨段选区可以保留。 ");
  const language = startRegion.dataset.language;
  const start = { node: range.startContainer, offset: range.startOffset };
  const end = { node: range.endContainer, offset: range.endOffset };
  const result: AnnotationTarget[] = [];
  for (const region of collectRegions(root)) {
    if (region.language !== language || !regionVisible(region.element) || region.element.hasAttribute("data-block-only")) continue;
    const selected = region.units.map((unit, index) => ({ unit, index })).filter(({ unit }) => compare(unit.end, start) > 0 && compare(unit.start, end) < 0);
    if (!selected.length) continue;
    let first = selected[0].index;
    let last = selected[selected.length - 1].index + 1;
    while (first < last && region.units[first].value === " ") first++;
    while (last > first && region.units[last - 1].value === " ") last--;
    if (last > first) result.push(makeTarget(region, first, last));
  }
  return result;
}

export function regionVisible(element: HTMLElement): boolean {
  for (let node: HTMLElement | null = element; node; node = node.parentElement) {
    if (node.hidden || node.style.display === "none" || node.getAttribute("aria-hidden") === "true") return false;
  }
  return true;
}

export function rangeForTarget(region: Region, target: AnnotationTarget): Range | null {
  const first = region.units[target.start];
  const last = region.units[target.end - 1];
  if (!first || !last) return null;
  const range = document.createRange();
  range.setStart(first.start.node, first.start.offset);
  range.setEnd(last.end.node, last.end.offset);
  return range;
}

export function sameSource(a: SourceIdentity, b: SourceIdentity): boolean {
  return a.library_prefix === b.library_prefix && a.item_key === b.item_key && a.attachment_key === b.attachment_key && a.sha256 === b.sha256;
}

export function resolveTarget(target: AnnotationTarget, regions: Region[], sameRevision: boolean): TargetResolution {
  const candidates = regions.filter((region) => region.language === target.language && region.field === target.field);
  const original = candidates.find((region) => region.blockId === target.block_id);
  if (sameRevision && original?.hash === target.content_hash && [...original.text].slice(target.start, target.end).join("") === target.exact) {
    return { status: "attached", target, region: original };
  }
  if (target.kind === "block") {
    const matches = candidates.filter((region) => region.hash === target.content_hash);
    if (matches.length === 1) return { status: "relocated", target: makeTarget(matches[0], 0, [...matches[0].text].length, "block"), region: matches[0] };
    return { status: "orphaned", target, reason: "整块内容已变化或出现多个相同块" };
  }
  if (!target.exact) return { status: "orphaned", target, reason: "摘录为空" };
  const matches: { region: Region; start: number; end: number }[] = [];
  const exactLength = [...target.exact].length;
  for (const region of candidates) {
    let offset = 0;
    while (offset <= region.text.length) {
      const index = region.text.indexOf(target.exact, offset);
      if (index < 0) break;
      const start = [...region.text.slice(0, index)].length;
      const end = start + exactLength;
      const points = [...region.text];
      const prefix = points.slice(Math.max(0, start - [...target.prefix].length), start).join("");
      const suffix = points.slice(end, end + [...target.suffix].length).join("");
      if (prefix === target.prefix && suffix === target.suffix) matches.push({ region, start, end });
      offset = index + 1;
    }
  }
  if (matches.length === 1) {
    const { region, start, end } = matches[0];
    return { status: "relocated", target: makeTarget(region, start, end), region };
  }
  return { status: "orphaned", target, reason: matches.length ? "摘录与上下文存在多个匹配" : "未找到相同的摘录与上下文" };
}

export function resolveAnnotation(annotation: Annotation, source: SourceIdentity, revision: string, regions: Region[]): TargetResolution[] {
  if (!sameSource(annotation.source, source)) return annotation.targets.map((target) => ({ status: "orphaned", target, reason: "源 PDF 或附件身份已经变化" }));
  return annotation.targets.map((target) => resolveTarget(target, regions, annotation.bundle_revision === revision));
}

export function uuid(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = bytesToHex(bytes);
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}
