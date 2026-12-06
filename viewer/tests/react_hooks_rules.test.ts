/**
 * Static Rules-of-Hooks guard across the entire viewer (`app/`, `components/`, `lib/`).
 *
 * Neither `tsc --noEmit`, `next build`, nor server-side `renderToStaticMarkup` tests
 * catch hooks called conditionally or after an early `return` — those only crash in
 * the browser on a subsequent render with React error #310 ("Rendered more hooks than
 * during the previous render", as happened in SelectionPanel.tsx after `if (!presence) return`).
 *
 * Uses the TypeScript compiler API (already in devDependencies, zero new deps) to walk
 * every React component and custom hook and fail CI if any `use*()` call occurs:
 *   1. after an early `return` or `throw` statement in the component/hook body,
 *   2. inside a conditional branch (`if`, `switch`, ternary `?:`, `&&`, `||`, `??`),
 *   3. inside a loop (`for`, `for..of`, `for..in`, `while`, `do..while`), or
 *   4. inside a nested non-component function/callback inside the component.
 */
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";
import ts from "typescript";

const HOOK_NAME = /^use[A-Z][A-Za-z0-9]*$/;
const COMPONENT_OR_HOOK_NAME = /^(?:[A-Z][A-Za-z0-9]*|use[A-Z][A-Za-z0-9]*)$/;

interface Violation {
  file: string;
  line: number;
  hook: string;
  reason: string;
}

function walkFiles(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = path.join(dir, entry);
    const st = statSync(full);
    if (st.isDirectory()) {
      if (entry === "node_modules" || entry === ".next" || entry === "out") continue;
      walkFiles(full, out);
    } else if (/\.(tsx|ts)$/.test(entry) && !entry.endsWith(".d.ts")) {
      out.push(full);
    }
  }
  return out;
}

function hookCallName(node: ts.CallExpression): string | null {
  if (ts.isIdentifier(node.expression) && HOOK_NAME.test(node.expression.text)) {
    return node.expression.text;
  }
  if (
    ts.isPropertyAccessExpression(node.expression) &&
    ts.isIdentifier(node.expression.expression) &&
    node.expression.expression.text === "React" &&
    HOOK_NAME.test(node.expression.name.text)
  ) {
    return `React.${node.expression.name.text}`;
  }
  return null;
}

function fnDisplayName(node: ts.FunctionLikeDeclaration): string | null {
  if (node.name && ts.isIdentifier(node.name)) return node.name.text;
  const parent = node.parent;
  if (parent && ts.isVariableDeclaration(parent) && ts.isIdentifier(parent.name)) {
    return parent.name.text;
  }
  if (parent && ts.isPropertyAssignment(parent) && ts.isIdentifier(parent.name)) {
    return parent.name.text;
  }
  return null;
}

function isFunctionLike(node: ts.Node): node is ts.FunctionLikeDeclaration {
  return (
    ts.isFunctionDeclaration(node) ||
    ts.isFunctionExpression(node) ||
    ts.isArrowFunction(node) ||
    ts.isMethodDeclaration(node)
  );
}

/** True if `stmt` contains a `return` or `throw` belonging to the enclosing function (not a nested fn). */
function containsEarlyExit(node: ts.Node): boolean {
  let found = false;
  function visit(n: ts.Node): void {
    if (found || isFunctionLike(n)) return;
    if (ts.isReturnStatement(n) || ts.isThrowStatement(n)) {
      found = true;
      return;
    }
    ts.forEachChild(n, visit);
  }
  visit(node);
  return found;
}

export function checkSourceForHookViolations(filename: string, sourceText: string): Violation[] {
  const sf = ts.createSourceFile(
    filename,
    sourceText,
    ts.ScriptTarget.Latest,
    true,
    filename.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS,
  );
  const violations: Violation[] = [];

  function report(node: ts.Node, hook: string, reason: string): void {
    const { line } = sf.getLineAndCharacterOfPosition(node.getStart(sf));
    violations.push({ file: filename, line: line + 1, hook, reason });
  }

  function scanExpressionOrStmt(node: ts.Node, branchReason: string | null): void {
    if (isFunctionLike(node)) {
      // A nested function inside a component might itself be a local helper component
      // (e.g. `const Row = () => { useState(...) }`) or a callback (`.map(...)`, `onClick`).
      const name = fnDisplayName(node);
      if (name && COMPONENT_OR_HOOK_NAME.test(name)) {
        inspectComponentOrHook(node);
      } else {
        scanNestedCallback(node);
      }
      return;
    }

    if (ts.isCallExpression(node)) {
      const hook = hookCallName(node);
      if (hook && branchReason) {
        report(node, hook, branchReason);
      }
    }

    if (
      ts.isIfStatement(node) ||
      ts.isSwitchStatement(node) ||
      ts.isConditionalExpression(node)
    ) {
      const reason = branchReason ?? "hook called conditionally";
      // Condition expression of `if (cond)` / `cond ? a : b` runs unconditionally,
      // but branches run conditionally.
      if (ts.isIfStatement(node)) {
        scanExpressionOrStmt(node.expression, branchReason);
        scanExpressionOrStmt(node.thenStatement, reason);
        if (node.elseStatement) scanExpressionOrStmt(node.elseStatement, reason);
        return;
      }
      if (ts.isConditionalExpression(node)) {
        scanExpressionOrStmt(node.condition, branchReason);
        scanExpressionOrStmt(node.whenTrue, reason);
        scanExpressionOrStmt(node.whenFalse, reason);
        return;
      }
      if (ts.isSwitchStatement(node)) {
        scanExpressionOrStmt(node.expression, branchReason);
        scanExpressionOrStmt(node.caseBlock, reason);
        return;
      }
    }

    if (
      ts.isBinaryExpression(node) &&
      (node.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken ||
        node.operatorToken.kind === ts.SyntaxKind.BarBarToken ||
        node.operatorToken.kind === ts.SyntaxKind.QuestionQuestionToken)
    ) {
      scanExpressionOrStmt(node.left, branchReason);
      scanExpressionOrStmt(node.right, branchReason ?? "hook called in short-circuit expression");
      return;
    }

    if (
      ts.isForStatement(node) ||
      ts.isForInStatement(node) ||
      ts.isForOfStatement(node) ||
      ts.isWhileStatement(node) ||
      ts.isDoStatement(node)
    ) {
      const reason = branchReason ?? "hook called inside a loop";
      ts.forEachChild(node, (child) => scanExpressionOrStmt(child, reason));
      return;
    }

    ts.forEachChild(node, (child) => scanExpressionOrStmt(child, branchReason));
  }

  function scanNestedCallback(fn: ts.FunctionLikeDeclaration): void {
    if (!fn.body) return;
    function walk(n: ts.Node): void {
      if (isFunctionLike(n)) {
        const name = fnDisplayName(n);
        if (name && COMPONENT_OR_HOOK_NAME.test(name)) {
          inspectComponentOrHook(n);
        } else {
          scanNestedCallback(n);
        }
        return;
      }
      if (ts.isCallExpression(n)) {
        const hook = hookCallName(n);
        if (hook) {
          report(n, hook, "hook called inside a nested callback or non-hook function");
        }
      }
      ts.forEachChild(n, walk);
    }
    ts.forEachChild(fn.body, walk);
  }

  function inspectComponentOrHook(fn: ts.FunctionLikeDeclaration): void {
    if (!fn.body) return;
    if (!ts.isBlock(fn.body)) {
      scanExpressionOrStmt(fn.body, null);
      return;
    }
    let sawEarlyExit = false;
    for (const stmt of fn.body.statements) {
      scanExpressionOrStmt(
        stmt,
        sawEarlyExit ? "hook called after an early return/throw (React error #310)" : null,
      );
      if (!sawEarlyExit && containsEarlyExit(stmt)) {
        sawEarlyExit = true;
      }
    }
  }

  function topWalk(node: ts.Node): void {
    if (isFunctionLike(node)) {
      const name = fnDisplayName(node);
      if (name && COMPONENT_OR_HOOK_NAME.test(name)) {
        inspectComponentOrHook(node);
      } else {
        scanNestedCallback(node);
      }
      return;
    }
    ts.forEachChild(node, topWalk);
  }

  topWalk(sf);
  return violations;
}

test("rules-of-hooks analyzer catches hooks after early return, in conditionals, loops, and callbacks", () => {
  const badEarlyReturn = `
    export function Broken({ ready }: { ready: boolean }) {
      const [x] = useState(0);
      if (!ready) return null;
      const y = useMemo(() => x + 1, [x]);
      return <div>{y}</div>;
    }
  `;
  const v1 = checkSourceForHookViolations("Broken.tsx", badEarlyReturn);
  assert.equal(v1.length, 1);
  assert.equal(v1[0].hook, "useMemo");
  assert.match(v1[0].reason, /early return/);

  const badConditional = `
    export function Cond({ flag }: { flag: boolean }) {
      if (flag) { useEffect(() => {}, []); }
      return null;
    }
  `;
  const v2 = checkSourceForHookViolations("Cond.tsx", badConditional);
  assert.equal(v2.length, 1);
  assert.equal(v2[0].hook, "useEffect");

  const good = `
    export function Good({ ready }: { ready: boolean }) {
      const [x] = useState(0);
      const y = useMemo(() => x + 1, [x]);
      if (!ready) return null;
      return <div>{y}</div>;
    }
  `;
  assert.deepEqual(checkSourceForHookViolations("Good.tsx", good), []);
});

test("every viewer component and custom hook obeys React Rules of Hooks", () => {
  const root = process.cwd();
  const dirs = ["app", "components", "lib"].map((d) => path.join(root, d));
  const files = dirs.flatMap((d) => walkFiles(d));
  assert.ok(files.length > 30, `expected >30 viewer source files, scanned ${files.length}`);

  const allViolations: Violation[] = [];
  for (const file of files) {
    const rel = path.relative(root, file);
    allViolations.push(...checkSourceForHookViolations(rel, readFileSync(file, "utf8")));
  }

  assert.equal(
    allViolations.length,
    0,
    "React Rules-of-Hooks violations found:\n" +
      allViolations.map((v) => `  ${v.file}:${v.line} ${v.hook} — ${v.reason}`).join("\n"),
  );
});
