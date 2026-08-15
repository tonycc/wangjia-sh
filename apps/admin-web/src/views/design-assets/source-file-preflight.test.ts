import { describe, expect, it } from "vitest";

import {
  preflightDesignAssetSourceFile,
  SourceFilePreflightError,
} from "./source-file-preflight";

interface TestZipEntry {
  name: string;
  data?: string | Uint8Array;
  compressedData?: Uint8Array;
  compressionMethod?: number;
  externalAttributes?: number;
}

function makeStoredZip(entries: TestZipEntry[]) {
  const encoder = new TextEncoder();
  const names = entries.map((entry) => encoder.encode(entry.name));
  const contents = entries.map((entry) => typeof entry.data === "string"
    ? encoder.encode(entry.data)
    : entry.data || new Uint8Array());
  const storedContents = entries.map((entry, index) => entry.compressedData || contents[index]);
  const localSize = names.reduce(
    (total, name, index) => total + 30 + name.length + storedContents[index].length,
    0,
  );
  const centralSize = names.reduce((total, name) => total + 46 + name.length, 0);
  const bytes = new Uint8Array(localSize + centralSize + 22);
  const view = new DataView(bytes.buffer);
  const localOffsets: number[] = [];
  let offset = 0;

  names.forEach((name, index) => {
    const content = contents[index];
    const storedContent = storedContents[index];
    localOffsets.push(offset);
    view.setUint32(offset, 0x04034b50, true);
    view.setUint16(offset + 4, 20, true);
    view.setUint16(offset + 8, entries[index].compressionMethod || 0, true);
    view.setUint32(offset + 18, storedContent.length, true);
    view.setUint32(offset + 22, content.length, true);
    view.setUint16(offset + 26, name.length, true);
    bytes.set(name, offset + 30);
    bytes.set(storedContent, offset + 30 + name.length);
    offset += 30 + name.length + storedContent.length;
  });

  const centralOffset = offset;
  names.forEach((name, index) => {
    view.setUint32(offset, 0x02014b50, true);
    view.setUint16(offset + 4, 0x0314, true);
    view.setUint16(offset + 6, 20, true);
    view.setUint16(offset + 10, entries[index].compressionMethod || 0, true);
    view.setUint32(offset + 20, storedContents[index].length, true);
    view.setUint32(offset + 24, contents[index].length, true);
    view.setUint16(offset + 28, name.length, true);
    view.setUint32(offset + 38, entries[index].externalAttributes || 0, true);
    view.setUint32(offset + 42, localOffsets[index], true);
    bytes.set(name, offset + 46);
    offset += 46 + name.length;
  });

  view.setUint32(offset, 0x06054b50, true);
  view.setUint16(offset + 8, entries.length, true);
  view.setUint16(offset + 10, entries.length, true);
  view.setUint32(offset + 12, centralSize, true);
  view.setUint32(offset + 16, centralOffset, true);
  return bytes;
}

describe("design asset source file preflight", () => {
  it("accepts one model and ignores macOS archive metadata", async () => {
    const file = new File(
      [
        makeStoredZip([
          {
            name: "chair/model.obj",
            data: "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n",
            compressionMethod: 8,
            compressedData: new Uint8Array([
              43, 83, 48, 0, 65, 174, 50, 5, 67, 40, 109,
              0, 98, 113, 165, 1, 73, 35, 5, 99, 46, 0,
            ]),
          },
          { name: "__MACOSX/chair/._model.obj" },
          { name: "chair/.DS_Store" },
        ]),
      ],
      "chair.zip",
      { type: "application/zip" },
    );

    await expect(preflightDesignAssetSourceFile(file)).resolves.toEqual({
      sourceFormat: "zip",
      ignoredArchiveMetadataCount: 2,
    });
  });

  it("rejects a missing OBJ material dependency before upload", async () => {
    const file = new File(
      [
        makeStoredZip([
          {
            name: "chair/model.obj",
            data: "mtllib materials.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n",
          },
        ]),
      ],
      "chair.zip",
      { type: "application/zip" },
    );

    await expect(preflightDesignAssetSourceFile(file)).rejects.toThrow(
      "OBJ 引用的 MTL“materials.mtl”不在 ZIP 内",
    );
  });

  it("rejects multiple real models before upload", async () => {
    const file = new File(
      [makeStoredZip([{ name: "chair.obj" }, { name: "chair.fbx" }])],
      "chair.zip",
      { type: "application/zip" },
    );

    await expect(preflightDesignAssetSourceFile(file)).rejects.toThrow(
      "ZIP 中检测到 2 个模型",
    );
  });

  it("rejects damaged ZIP and ASCII FBX files", async () => {
    const damagedZip = new File(["not-a-zip"], "chair.zip", {
      type: "application/zip",
    });
    const asciiFbx = new File(["; FBX 7.7.0 project file\n"], "chair.fbx", {
      type: "application/octet-stream",
    });

    await expect(preflightDesignAssetSourceFile(damagedZip)).rejects.toThrow(
      SourceFilePreflightError,
    );
    await expect(preflightDesignAssetSourceFile(damagedZip)).rejects.toThrow(
      "ZIP 文件结构无效",
    );
    await expect(preflightDesignAssetSourceFile(asciiFbx)).rejects.toThrow(
      "ASCII FBX",
    );
  });

  it("rejects unsafe archive paths", async () => {
    const file = new File(
      [makeStoredZip([{ name: "../chair.obj" }])],
      "chair.zip",
      { type: "application/zip" },
    );

    await expect(preflightDesignAssetSourceFile(file)).rejects.toThrow("不安全路径");
  });
});
