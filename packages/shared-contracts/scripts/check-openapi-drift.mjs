import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import ts from "typescript";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const packageRoot = path.resolve(scriptDir, "..");
const styleCodesPath = path.join(packageRoot, "src", "style-codes.ts");
const wallEditingPath = path.join(packageRoot, "src", "wall-editing.ts");
const openapiPath = path.resolve(packageRoot, "..", "api-client", "openapi.json");

function readJson(filePath) {
  return JSON.parse(fs.readFileSync(filePath, "utf8"));
}

function unwrapExpression(expression) {
  if (ts.isAsExpression(expression) || ts.isSatisfiesExpression(expression)) {
    return unwrapExpression(expression.expression);
  }
  return expression;
}

function extractStringArrayConst(sourcePath, exportName) {
  const sourceText = fs.readFileSync(sourcePath, "utf8");
  const sourceFile = ts.createSourceFile(
    sourcePath,
    sourceText,
    ts.ScriptTarget.ES2022,
    true,
    ts.ScriptKind.TS,
  );

  for (const statement of sourceFile.statements) {
    if (!ts.isVariableStatement(statement)) {
      continue;
    }
    for (const declaration of statement.declarationList.declarations) {
      if (!ts.isIdentifier(declaration.name) || declaration.name.text !== exportName) {
        continue;
      }
      if (!declaration.initializer) {
        throw new Error(`${exportName} has no initializer`);
      }
      const initializer = unwrapExpression(declaration.initializer);
      if (!ts.isArrayLiteralExpression(initializer)) {
        throw new Error(`${exportName} must be a string literal array`);
      }
      return initializer.elements.map((element) => {
        if (!ts.isStringLiteral(element)) {
          throw new Error(`${exportName} must contain only string literals`);
        }
        return element.text;
      });
    }
  }

  throw new Error(`Cannot find exported const ${exportName} in ${sourcePath}`);
}

function getOpenApiEnum(openapi, schemaName) {
  const schema = openapi.components?.schemas?.[schemaName];
  if (!schema || !Array.isArray(schema.enum)) {
    throw new Error(`OpenAPI schema ${schemaName} must define an enum`);
  }
  return schema.enum;
}

function assertSubset({ sourceName, sourceValues, targetName, targetValues }) {
  const targetSet = new Set(targetValues);
  const missing = sourceValues.filter((value) => !targetSet.has(value));
  if (missing.length > 0) {
    throw new Error(
      `${sourceName} contains values not present in ${targetName}: ${missing.join(", ")}`,
    );
  }
}

function assertSameValues({ sourceName, sourceValues, targetName, targetValues }) {
  assertSubset({ sourceName, sourceValues, targetName, targetValues });
  assertSubset({
    sourceName: targetName,
    sourceValues: targetValues,
    targetName: sourceName,
    targetValues: sourceValues,
  });
}

const openapi = readJson(openapiPath);
const styleCodes = extractStringArrayConst(styleCodesPath, "STYLE_CODES");
const openapiStyleCodes = getOpenApiEnum(openapi, "StyleCode");
const wallEditOperationTypes = extractStringArrayConst(
  wallEditingPath,
  "WALL_EDIT_OPERATION_TYPES",
);
const wallEditBlockedReasons = extractStringArrayConst(
  wallEditingPath,
  "WALL_EDIT_BLOCKED_REASONS",
);
const wallEditErrorCodes = extractStringArrayConst(
  wallEditingPath,
  "WALL_EDIT_ERROR_CODES",
);
const openapiWallEditErrorCodes = getOpenApiEnum(openapi, "WallEditErrorCode");
const openapiWallEditOperationTypes = getOpenApiEnum(openapi, "WallEditOperationType");
const openapiWallEditBlockedReasons = getOpenApiEnum(openapi, "WallEditBlockedReason");

assertSubset({
  sourceName: "STYLE_CODES",
  sourceValues: styleCodes,
  targetName: "OpenAPI StyleCode",
  targetValues: openapiStyleCodes,
});

assertSameValues({
  sourceName: "WALL_EDIT_OPERATION_TYPES",
  sourceValues: wallEditOperationTypes,
  targetName: "OpenAPI WallEditOperationType",
  targetValues: openapiWallEditOperationTypes,
});

assertSameValues({
  sourceName: "WALL_EDIT_BLOCKED_REASONS",
  sourceValues: wallEditBlockedReasons,
  targetName: "OpenAPI WallEditBlockedReason",
  targetValues: openapiWallEditBlockedReasons,
});

assertSubset({
  sourceName: "WALL_EDIT_BLOCKED_REASONS",
  sourceValues: wallEditBlockedReasons,
  targetName: "OpenAPI WallEditErrorCode",
  targetValues: openapiWallEditErrorCodes,
});

assertSameValues({
  sourceName: "WALL_EDIT_ERROR_CODES",
  sourceValues: wallEditErrorCodes,
  targetName: "OpenAPI WallEditErrorCode",
  targetValues: openapiWallEditErrorCodes,
});

console.log("shared-contracts OpenAPI drift check passed");
