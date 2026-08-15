const MAX_SOURCE_BYTES = 200 * 1024 * 1024;
const MAX_ZIP_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024;
const MAX_ZIP_COMPRESSION_RATIO = 100;
const MAX_ZIP_FILE_COUNT = 4096;
const ZIP_EOCD_MIN_BYTES = 22;
const ZIP_MAX_COMMENT_BYTES = 0xffff;
const ZIP_CENTRAL_HEADER_BYTES = 46;
const ZIP_LOCAL_HEADER_BYTES = 30;
const ZIP_EOCD_SIGNATURE = 0x06054b50;
const ZIP_CENTRAL_SIGNATURE = 0x02014b50;
const ZIP_LOCAL_SIGNATURE = 0x04034b50;
const MAX_MODEL_TEXT_LINE_BYTES = 1024 * 1024;
const FBX_BINARY_HEADER = new Uint8Array([
  0x4b, 0x61, 0x79, 0x64, 0x61, 0x72, 0x61, 0x20,
  0x46, 0x42, 0x58, 0x20, 0x42, 0x69, 0x6e, 0x61,
  0x72, 0x79, 0x20, 0x20, 0x00, 0x1a, 0x00,
]);

export type DesignAssetSourceFormat = "fbx" | "obj" | "zip";

export interface SourceFilePreflightResult {
  sourceFormat: DesignAssetSourceFormat;
  ignoredArchiveMetadataCount: number;
}

export class SourceFilePreflightError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "SourceFilePreflightError";
  }
}

interface ZipEntry {
  path: string;
  parts: string[];
  directory: boolean;
  flags: number;
  compressionMethod: number;
  compressedSize: number;
  uncompressedSize: number;
  localHeaderOffset: number;
}

const MTL_TEXTURE_DIRECTIVES = new Set([
  "bump",
  "decal",
  "disp",
  "map_bump",
  "map_d",
  "map_ka",
  "map_kd",
  "map_ke",
  "map_ks",
  "map_ns",
  "norm",
  "refl",
]);
const MTL_FIXED_OPTION_ARITY: Record<string, number> = {
  "-blendu": 1,
  "-blendv": 1,
  "-boost": 1,
  "-bm": 1,
  "-cc": 1,
  "-clamp": 1,
  "-imfchan": 1,
  "-mm": 2,
  "-texres": 1,
  "-type": 1,
};
const MTL_VECTOR_OPTIONS = new Set(["-o", "-s", "-t"]);
const TEXTURE_EXTENSIONS = new Set([
  ".bmp",
  ".exr",
  ".hdr",
  ".jpeg",
  ".jpg",
  ".png",
  ".tga",
  ".tif",
  ".tiff",
  ".webp",
]);

export async function preflightDesignAssetSourceFile(
  file: File,
): Promise<SourceFilePreflightResult> {
  const sourceFormat = validateFileMetadata(file);
  if (sourceFormat === "fbx") {
    await validateFbxHeader(file);
  }
  if (sourceFormat === "obj") {
    await inspectObjStream(blobToStream(file), file.size);
  }
  if (sourceFormat === "zip") {
    return validateZipDirectory(file);
  }
  return { sourceFormat, ignoredArchiveMetadataCount: 0 };
}

function validateFileMetadata(file: File): DesignAssetSourceFormat {
  const fileName = file.name.trim();
  if (!fileName || fileName.includes("/") || fileName.includes("\\")) {
    throw new SourceFilePreflightError("源文件名无效，请重新选择文件");
  }
  const extension = fileName.includes(".")
    ? fileName.slice(fileName.lastIndexOf(".") + 1).toLowerCase()
    : "";
  if (extension !== "fbx" && extension !== "obj" && extension !== "zip") {
    throw new SourceFilePreflightError("源模型只支持 FBX、OBJ 或 ZIP 格式");
  }
  if (file.size <= 0 || file.size > MAX_SOURCE_BYTES) {
    throw new SourceFilePreflightError("源模型必须大于 0 且不超过 200 MiB");
  }
  return extension;
}

async function validateFbxHeader(file: File) {
  const header = new Uint8Array(await readBlob(file.slice(0, 256)));
  validateFbxHeaderBytes(header);
}

function validateFbxHeaderBytes(header: Uint8Array) {
  if (startsWithBytes(header, FBX_BINARY_HEADER)) return;

  let offset = 0;
  while (offset < header.length && isAsciiWhitespace(header[offset])) offset += 1;
  const asciiPrefix = new TextEncoder().encode("; FBX");
  if (startsWithBytes(header.slice(offset), asciiPrefix)) {
    throw new SourceFilePreflightError(
      "检测到 ASCII FBX，当前仅支持 Binary FBX；请重新导出 Binary FBX 或改用 OBJ",
    );
  }
  throw new SourceFilePreflightError("FBX 文件签名无效，请确认文件未损坏且扩展名正确");
}

async function validateZipDirectory(file: File): Promise<SourceFilePreflightResult> {
  if (file.size < ZIP_EOCD_MIN_BYTES) {
    throw new SourceFilePreflightError("ZIP 文件结构无效，请重新压缩后再上传");
  }

  const tailSize = Math.min(file.size, ZIP_EOCD_MIN_BYTES + ZIP_MAX_COMMENT_BYTES);
  const tailStart = file.size - tailSize;
  const tail = new Uint8Array(await readBlob(file.slice(tailStart)));
  const tailView = new DataView(tail.buffer, tail.byteOffset, tail.byteLength);
  const eocdOffset = findEndOfCentralDirectory(tailView);
  if (eocdOffset < 0) {
    throw new SourceFilePreflightError("ZIP 文件结构无效，请重新压缩后再上传");
  }

  const diskNumber = tailView.getUint16(eocdOffset + 4, true);
  const centralDirectoryDisk = tailView.getUint16(eocdOffset + 6, true);
  const entriesOnDisk = tailView.getUint16(eocdOffset + 8, true);
  const entryCount = tailView.getUint16(eocdOffset + 10, true);
  const centralDirectorySize = tailView.getUint32(eocdOffset + 12, true);
  const centralDirectoryOffset = tailView.getUint32(eocdOffset + 16, true);

  if (diskNumber !== 0 || centralDirectoryDisk !== 0 || entriesOnDisk !== entryCount) {
    throw new SourceFilePreflightError("不支持分卷 ZIP，请将模型重新压缩为单个 ZIP 文件");
  }
  if (
    entryCount === 0xffff
    || centralDirectorySize === 0xffffffff
    || centralDirectoryOffset === 0xffffffff
  ) {
    throw new SourceFilePreflightError(
      "当前不支持 ZIP64 预检，请重新压缩为普通 ZIP 后再上传",
    );
  }
  if (entryCount > MAX_ZIP_FILE_COUNT) {
    throw new SourceFilePreflightError(
      `ZIP 包含 ${entryCount} 个条目，最多允许 ${MAX_ZIP_FILE_COUNT} 个`,
    );
  }

  const eocdAbsoluteOffset = tailStart + eocdOffset;
  if (
    centralDirectoryOffset + centralDirectorySize > eocdAbsoluteOffset
    || centralDirectoryOffset + centralDirectorySize > file.size
  ) {
    throw new SourceFilePreflightError("ZIP 中央目录损坏，请重新压缩后再上传");
  }

  const centralDirectory = new Uint8Array(
    await readBlob(
      file.slice(
        centralDirectoryOffset,
        centralDirectoryOffset + centralDirectorySize,
      ),
    ),
  );
  const entries = parseCentralDirectory(centralDirectory, entryCount);
  let totalUncompressedSize = 0;
  let ignoredArchiveMetadataCount = 0;
  const normalizedNames = new Set<string>();
  const modelEntries: ZipEntry[] = [];
  const usableEntries: ZipEntry[] = [];

  for (const entry of entries) {
    const normalizedKey = entry.path.toLocaleLowerCase("en-US");
    if (normalizedNames.has(normalizedKey)) {
      throw new SourceFilePreflightError("ZIP 包含重复或仅大小写不同的路径，请整理后重新压缩");
    }
    normalizedNames.add(normalizedKey);

    if (entry.directory) continue;
    totalUncompressedSize += entry.uncompressedSize;
    if (totalUncompressedSize > MAX_ZIP_UNCOMPRESSED_BYTES) {
      throw new SourceFilePreflightError("ZIP 解压后内容超过 1 GiB 安全上限");
    }
    if (
      entry.uncompressedSize > 0
      && (
        entry.compressedSize <= 0
        || entry.uncompressedSize / entry.compressedSize > MAX_ZIP_COMPRESSION_RATIO
      )
    ) {
      throw new SourceFilePreflightError(`ZIP 条目“${entry.path}”压缩比超过安全上限`);
    }
    if (isIgnoredArchiveMetadata(entry.parts)) {
      ignoredArchiveMetadataCount += 1;
      continue;
    }
    usableEntries.push(entry);
    if (/\.(fbx|obj)$/i.test(entry.path)) modelEntries.push(entry);
  }

  if (modelEntries.length === 0) {
    throw new SourceFilePreflightError(
      "ZIP 中未找到 FBX 或 OBJ 模型，请确保压缩包内包含且只包含一个模型文件",
    );
  }
  if (modelEntries.length > 1) {
    const examples = modelEntries.slice(0, 3).map((entry) => `“${entry.path}”`).join("、");
    const suffix = modelEntries.length > 3 ? "等" : "";
    throw new SourceFilePreflightError(
      `ZIP 中检测到 ${modelEntries.length} 个模型（${examples}${suffix}），请只保留一个 FBX 或 OBJ`,
    );
  }

  await inspectArchivedModel(
    file,
    modelEntries[0],
    usableEntries,
    centralDirectoryOffset,
  );

  return {
    sourceFormat: "zip",
    ignoredArchiveMetadataCount,
  };
}

function findEndOfCentralDirectory(view: DataView) {
  for (let offset = view.byteLength - ZIP_EOCD_MIN_BYTES; offset >= 0; offset -= 1) {
    if (view.getUint32(offset, true) !== ZIP_EOCD_SIGNATURE) continue;
    const commentLength = view.getUint16(offset + 20, true);
    if (offset + ZIP_EOCD_MIN_BYTES + commentLength === view.byteLength) return offset;
  }
  return -1;
}

function parseCentralDirectory(bytes: Uint8Array, expectedEntryCount: number): ZipEntry[] {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const entries: ZipEntry[] = [];
  let offset = 0;

  while (entries.length < expectedEntryCount) {
    if (
      offset + ZIP_CENTRAL_HEADER_BYTES > view.byteLength
      || view.getUint32(offset, true) !== ZIP_CENTRAL_SIGNATURE
    ) {
      throw new SourceFilePreflightError("ZIP 中央目录损坏，请重新压缩后再上传");
    }
    const flags = view.getUint16(offset + 8, true);
    const compressionMethod = view.getUint16(offset + 10, true);
    const compressedSize = view.getUint32(offset + 20, true);
    const uncompressedSize = view.getUint32(offset + 24, true);
    const fileNameLength = view.getUint16(offset + 28, true);
    const extraLength = view.getUint16(offset + 30, true);
    const commentLength = view.getUint16(offset + 32, true);
    const externalAttributes = view.getUint32(offset + 38, true);
    const localHeaderOffset = view.getUint32(offset + 42, true);
    const entryLength = ZIP_CENTRAL_HEADER_BYTES + fileNameLength + extraLength + commentLength;
    if (fileNameLength === 0 || offset + entryLength > view.byteLength) {
      throw new SourceFilePreflightError("ZIP 中央目录损坏，请重新压缩后再上传");
    }
    if (flags & 0x1) {
      throw new SourceFilePreflightError("ZIP 包含加密条目，暂不支持密码保护的压缩包");
    }

    const fileNameBytes = bytes.subarray(
      offset + ZIP_CENTRAL_HEADER_BYTES,
      offset + ZIP_CENTRAL_HEADER_BYTES + fileNameLength,
    );
    const rawPath = decodeZipFileName(fileNameBytes, flags).replace(/\\/g, "/");
    const parts = validateAndNormalizeZipPath(rawPath);
    const unixFileType = (externalAttributes >>> 16) & 0xf000;
    if (unixFileType !== 0 && unixFileType !== 0x4000 && unixFileType !== 0x8000) {
      throw new SourceFilePreflightError(
        `ZIP 条目“${parts.join("/")}”不是普通文件或目录，请移除后重试`,
      );
    }
    const directory = rawPath.endsWith("/") || unixFileType === 0x4000;
    entries.push({
      path: parts.join("/"),
      parts,
      directory,
      flags,
      compressionMethod,
      compressedSize,
      uncompressedSize,
      localHeaderOffset,
    });
    offset += entryLength;
  }

  if (offset !== view.byteLength) {
    throw new SourceFilePreflightError("ZIP 中央目录条目数量不一致，请重新压缩后再上传");
  }
  return entries;
}

function decodeZipFileName(bytes: Uint8Array, flags: number) {
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    const encodingHint = flags & 0x800
      ? "ZIP 文件名的 UTF-8 编码无效"
      : "ZIP 文件名未使用 UTF-8 编码";
    throw new SourceFilePreflightError(
      `${encodingHint}，请将模型、MTL 和贴图改为英文文件名后重新压缩`,
    );
  }
}

async function inspectArchivedModel(
  file: File,
  model: ZipEntry,
  entries: ZipEntry[],
  archiveDataEnd: number,
) {
  const stream = await openZipEntryStream(file, model, archiveDataEnd);
  if (model.path.toLowerCase().endsWith(".fbx")) {
    validateFbxHeaderBytes(await readStreamPrefix(stream, 256));
    return;
  }

  const materialReferences = await inspectObjStream(stream, model.uncompressedSize);
  const files = new Map(entries.map((entry) => [entry.path, entry]));
  const inspectedMaterials = new Set<string>();
  for (const reference of materialReferences) {
    const materialPath = resolveArchiveReference(model.parts.slice(0, -1), reference);
    const material = files.get(materialPath);
    if (!material) {
      throw new SourceFilePreflightError(
        `OBJ 引用的 MTL“${reference.path}”不在 ZIP 内，请将 MTL 与 OBJ 一起打包并保持相对路径一致`,
      );
    }
    if (inspectedMaterials.has(materialPath)) continue;
    inspectedMaterials.add(materialPath);
    const materialStream = await openZipEntryStream(file, material, archiveDataEnd);
    const textureReferences = await inspectMtlStream(
      materialStream,
      material.uncompressedSize,
    );
    for (const textureReference of textureReferences) {
      const texturePath = resolveArchiveReference(
        material.parts.slice(0, -1),
        textureReference,
      );
      if (!files.has(texturePath)) {
        throw new SourceFilePreflightError(
          `MTL 引用的贴图“${textureReference.path}”不在 ZIP 内，请补齐贴图并保持相对路径一致`,
        );
      }
    }
  }
}

async function openZipEntryStream(
  file: File,
  entry: ZipEntry,
  archiveDataEnd: number,
): Promise<ReadableStream<Uint8Array>> {
  if (entry.localHeaderOffset + ZIP_LOCAL_HEADER_BYTES > archiveDataEnd) {
    throw new SourceFilePreflightError(`ZIP 条目“${entry.path}”的本地文件头损坏`);
  }
  const header = new Uint8Array(
    await readBlob(
      file.slice(
        entry.localHeaderOffset,
        entry.localHeaderOffset + ZIP_LOCAL_HEADER_BYTES,
      ),
    ),
  );
  const view = new DataView(header.buffer, header.byteOffset, header.byteLength);
  if (view.getUint32(0, true) !== ZIP_LOCAL_SIGNATURE) {
    throw new SourceFilePreflightError(`ZIP 条目“${entry.path}”的本地文件头损坏`);
  }
  const localFlags = view.getUint16(6, true);
  const localCompressionMethod = view.getUint16(8, true);
  const fileNameLength = view.getUint16(26, true);
  const extraLength = view.getUint16(28, true);
  if (localFlags & 0x1) {
    throw new SourceFilePreflightError("ZIP 包含加密条目，暂不支持密码保护的压缩包");
  }
  if (localCompressionMethod !== entry.compressionMethod) {
    throw new SourceFilePreflightError(`ZIP 条目“${entry.path}”的压缩信息不一致`);
  }

  const fileNameStart = entry.localHeaderOffset + ZIP_LOCAL_HEADER_BYTES;
  const dataStart = fileNameStart + fileNameLength + extraLength;
  const dataEnd = dataStart + entry.compressedSize;
  if (dataEnd > archiveDataEnd || dataStart < fileNameStart) {
    throw new SourceFilePreflightError(`ZIP 条目“${entry.path}”的数据范围无效`);
  }
  const localFileName = decodeZipFileName(
    new Uint8Array(await readBlob(file.slice(fileNameStart, fileNameStart + fileNameLength))),
    localFlags,
  ).replace(/\\/g, "/");
  if (validateAndNormalizeZipPath(localFileName).join("/") !== entry.path) {
    throw new SourceFilePreflightError(`ZIP 条目“${entry.path}”的目录记录不一致`);
  }

  const compressedStream = blobToStream(file.slice(dataStart, dataEnd));
  if (entry.compressionMethod === 0) {
    if (entry.compressedSize !== entry.uncompressedSize) {
      throw new SourceFilePreflightError(`ZIP 条目“${entry.path}”的存储大小不一致`);
    }
    return compressedStream;
  }
  if (entry.compressionMethod !== 8) {
    throw new SourceFilePreflightError(
      `ZIP 条目“${entry.path}”未使用标准 Deflate 压缩，请重新压缩后上传`,
    );
  }
  if (typeof DecompressionStream === "undefined") {
    throw new SourceFilePreflightError(
      "当前浏览器无法预检压缩内容，请升级 Chrome 或 Edge 后重试",
    );
  }
  try {
    const decompressor = new DecompressionStream("deflate-raw") as unknown as TransformStream<
      Uint8Array,
      Uint8Array
    >;
    return compressedStream.pipeThrough(decompressor);
  } catch {
    throw new SourceFilePreflightError(`ZIP 条目“${entry.path}”无法解压，请重新压缩后上传`);
  }
}

async function readStreamPrefix(stream: ReadableStream<Uint8Array>, limit: number) {
  const reader = stream.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    while (total < limit) {
      const { done, value } = await reader.read();
      if (done) break;
      const retained = value.subarray(0, Math.min(value.length, limit - total));
      chunks.push(retained);
      total += retained.length;
    }
    await reader.cancel();
  } catch (error) {
    await reader.cancel(error).catch(() => undefined);
    throw new SourceFilePreflightError("ZIP 中的模型内容无法读取，请重新压缩后上传");
  } finally {
    reader.releaseLock();
  }
  const prefix = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    prefix.set(chunk, offset);
    offset += chunk.length;
  }
  return prefix;
}

interface RelativeReference {
  path: string;
  parts: string[];
}

async function inspectObjStream(
  stream: ReadableStream<Uint8Array>,
  expectedSize: number,
): Promise<RelativeReference[]> {
  let vertexCount = 0;
  let faceCount = 0;
  const materialReferences: RelativeReference[] = [];
  await forEachTextDirective(stream, expectedSize, "OBJ", (directive, payload) => {
    if (directive === "v") vertexCount += 1;
    if (directive === "f") faceCount += 1;
    if (directive === "mtllib") {
      materialReferences.push(...parseReferenceList(payload, new Set([".mtl"])));
    }
    if (directive === "call" || directive === "csh") {
      throw new SourceFilePreflightError("OBJ 不允许执行或引用外部命令");
    }
  });
  if (vertexCount < 3 || faceCount < 1) {
    throw new SourceFilePreflightError("OBJ 文件缺少有效的顶点或面数据");
  }
  return materialReferences;
}

async function inspectMtlStream(
  stream: ReadableStream<Uint8Array>,
  expectedSize: number,
): Promise<RelativeReference[]> {
  const textureReferences: RelativeReference[] = [];
  await forEachTextDirective(stream, expectedSize, "MTL", (directive, payload) => {
    if (MTL_TEXTURE_DIRECTIVES.has(directive)) {
      textureReferences.push(parseMtlTextureReference(payload));
    }
  });
  return textureReferences;
}

async function forEachTextDirective(
  stream: ReadableStream<Uint8Array>,
  expectedSize: number,
  label: string,
  visit: (directive: string, payload: string) => void,
) {
  const reader = stream.getReader();
  const decoder = new TextDecoder("utf-8");
  let total = 0;
  let pending = "";
  const processLine = (rawLine: string) => {
    const line = rawLine.endsWith("\r") ? rawLine.slice(0, -1) : rawLine;
    if (line.length > MAX_MODEL_TEXT_LINE_BYTES) {
      throw new SourceFilePreflightError(`${label} 文件包含超长文本行`);
    }
    const stripped = line.trim();
    if (!stripped || stripped.startsWith("#")) return;
    const separator = stripped.search(/\s/);
    const directive = (separator < 0 ? stripped : stripped.slice(0, separator)).toLowerCase();
    const payload = separator < 0 ? "" : stripped.slice(separator).trim();
    visit(directive, payload);
  };

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > expectedSize) {
        throw new SourceFilePreflightError(`${label} 文件解压后的大小与 ZIP 目录不一致`);
      }
      if (value.includes(0)) {
        throw new SourceFilePreflightError(`${label} 文件包含非法二进制内容`);
      }
      const lines = `${pending}${decoder.decode(value, { stream: true })}`.split("\n");
      pending = lines.pop() || "";
      for (const line of lines) processLine(line);
      if (pending.length > MAX_MODEL_TEXT_LINE_BYTES) {
        throw new SourceFilePreflightError(`${label} 文件包含超长文本行`);
      }
    }
    pending += decoder.decode();
    if (pending) processLine(pending);
    if (total !== expectedSize) {
      throw new SourceFilePreflightError(`${label} 文件解压后的大小与 ZIP 目录不一致`);
    }
  } catch (error) {
    await reader.cancel(error).catch(() => undefined);
    if (error instanceof SourceFilePreflightError) throw error;
    throw new SourceFilePreflightError(`${label} 文件无法读取，请确认压缩包未损坏`);
  } finally {
    reader.releaseLock();
  }
}

function parseReferenceList(payload: string, allowedExtensions: Set<string>) {
  const tokens = shellSplit(payload.replace(/\\/g, "/"));
  if (tokens.length === 0) {
    throw new SourceFilePreflightError("OBJ/MTL 文件引用不能为空");
  }
  return tokens.map((token) => safeRelativeReference(token, allowedExtensions));
}

function parseMtlTextureReference(payload: string) {
  const tokens = shellSplit(payload.replace(/\\/g, "/"));
  let index = 0;
  while (index < tokens.length && tokens[index].startsWith("-")) {
    const option = tokens[index].toLowerCase();
    index += 1;
    if (MTL_VECTOR_OPTIONS.has(option)) {
      let consumed = 0;
      while (index < tokens.length && consumed < 3 && isNumber(tokens[index])) {
        index += 1;
        consumed += 1;
      }
      if (consumed === 0) {
        throw new SourceFilePreflightError(`MTL 选项 ${option} 缺少参数`);
      }
      continue;
    }
    const arity = MTL_FIXED_OPTION_ARITY[option];
    if (arity === undefined || index + arity > tokens.length) {
      throw new SourceFilePreflightError(`MTL 选项 ${option} 不受支持`);
    }
    index += arity;
  }
  if (index >= tokens.length) {
    throw new SourceFilePreflightError("MTL 贴图引用不能为空");
  }
  return safeRelativeReference(tokens.slice(index).join(" "), TEXTURE_EXTENSIONS);
}

function safeRelativeReference(value: string, allowedExtensions: Set<string>): RelativeReference {
  const normalized = value.trim().replace(/\\/g, "/");
  const rawParts = normalized.split("/");
  const extensionOffset = normalized.lastIndexOf(".");
  const extension = extensionOffset >= 0 ? normalized.slice(extensionOffset).toLowerCase() : "";
  if (
    !normalized
    || normalized.startsWith("/")
    || normalized.startsWith("~")
    || normalized.includes("://")
    || normalized.includes("\ufffd")
    || [...normalized].some((character) => character.charCodeAt(0) < 32)
    || rawParts.includes("..")
    || rawParts[0]?.endsWith(":")
    || !allowedExtensions.has(extension)
  ) {
    throw new SourceFilePreflightError("OBJ/MTL 只能引用 ZIP 内的相对路径");
  }
  const parts = rawParts.filter((part) => part && part !== ".");
  return { path: parts.join("/"), parts };
}

function resolveArchiveReference(baseParts: string[], reference: RelativeReference) {
  return [...baseParts, ...reference.parts].join("/");
}

function shellSplit(value: string) {
  const tokens: string[] = [];
  let token = "";
  let quote = "";
  let tokenStarted = false;
  for (const character of value) {
    if (quote) {
      if (character === quote) {
        quote = "";
      } else {
        token += character;
      }
      tokenStarted = true;
      continue;
    }
    if (character === "\"" || character === "'") {
      quote = character;
      tokenStarted = true;
      continue;
    }
    if (/\s/.test(character)) {
      if (tokenStarted) {
        tokens.push(token);
        token = "";
        tokenStarted = false;
      }
      continue;
    }
    token += character;
    tokenStarted = true;
  }
  if (quote) {
    throw new SourceFilePreflightError("OBJ/MTL 文件引用语法无效");
  }
  if (tokenStarted) tokens.push(token);
  return tokens;
}

function isNumber(value: string) {
  return value.trim() !== "" && Number.isFinite(Number(value));
}

function validateAndNormalizeZipPath(rawPath: string) {
  if (
    !rawPath
    || rawPath.startsWith("/")
    || rawPath.includes("\0")
    || [...rawPath].some((character) => character.charCodeAt(0) < 32)
  ) {
    throw new SourceFilePreflightError("ZIP 包含不安全的绝对路径或非法文件名");
  }
  const rawParts = rawPath.split("/");
  if (rawParts.includes("..") || rawParts[0]?.endsWith(":")) {
    throw new SourceFilePreflightError("ZIP 包含可能越界的不安全路径");
  }
  const parts = rawParts.filter((part) => part && part !== ".");
  if (parts.length === 0) {
    throw new SourceFilePreflightError("ZIP 包含无效文件路径");
  }
  return parts;
}

function isIgnoredArchiveMetadata(parts: string[]) {
  const fileName = parts[parts.length - 1] || "";
  return parts.some((part) => part.toLocaleLowerCase("en-US") === "__macosx")
    || fileName === ".DS_Store"
    || fileName.startsWith("._");
}

function startsWithBytes(value: Uint8Array, prefix: Uint8Array) {
  if (value.length < prefix.length) return false;
  return prefix.every((byte, index) => value[index] === byte);
}

function isAsciiWhitespace(value: number) {
  return value === 0x09 || value === 0x0a || value === 0x0d || value === 0x20;
}

async function readBlob(blob: Blob): Promise<ArrayBuffer> {
  if (typeof blob.arrayBuffer === "function") return blob.arrayBuffer();
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.addEventListener("load", () => resolve(reader.result as ArrayBuffer));
    reader.addEventListener("error", () => reject(reader.error || new Error("文件读取失败")));
    reader.readAsArrayBuffer(blob);
  });
}

function blobToStream(blob: Blob): ReadableStream<Uint8Array> {
  if (typeof blob.stream === "function") return blob.stream();
  return new ReadableStream<Uint8Array>({
    async start(controller) {
      try {
        controller.enqueue(new Uint8Array(await readBlob(blob)));
        controller.close();
      } catch (error) {
        controller.error(error);
      }
    },
  });
}
