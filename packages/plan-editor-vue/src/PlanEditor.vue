<template>
  <div class="plan-editor-root">
    <div v-if="errorMessage || notice" class="editor-alerts">
      <el-alert v-if="errorMessage" :title="errorMessage" type="error" show-icon @close="errorMessage = ''" />
      <el-alert v-if="notice" :title="notice" type="success" show-icon @close="notice = ''" />
    </div>

    <!-- 保存完成后草稿会换成提交时的版本，期间的修改会丢失，因此锁定编辑。 -->
    <div class="plan-editor" :inert="saving || undefined">
      <template v-if="canvas">
        <div class="editor-toolbar">
          <slot name="leading" />
          <div v-if="!phone" class="toolbar-heading" :title="hint">
            <div class="title-row">
              <h2 v-if="title !== undefined" class="editor-title">{{ title }}</h2>
              <input
                v-else
                class="editor-title editor-title-input"
                aria-label="方案名"
                maxlength="128"
                :value="typedName ?? planName"
                @input="typedName = ($event.target as HTMLInputElement).value"
                @change="renamePlan"
                @blur="typedName = null"
                @keydown.enter="!$event.isComposing && ($event.target as HTMLInputElement).blur()"
              />
              <span class="status-badge">{{ furnitureCount }} 件家具</span>
              <span v-if="outsideFurnitureIds.length > 0" class="status-badge status-badge-danger">
                {{ outsideFurnitureIds.length }} 件在房间外
              </span>
              <span v-if="wallIssueIds.size > 0" class="status-badge status-badge-danger" data-testid="wall-issue-badge">
                {{ wallIssueIds.size }} 件墙饰待调整
              </span>
              <slot name="status" />
            </div>
          </div>
          <div class="toolbar-actions">
            <div class="mode-switch" role="group" aria-label="视角切换" data-testid="view-dimension-switch">
              <button
                type="button"
                class="mode-pill"
                :class="{ active: viewDimension === '2d' }"
                data-view="2d"
                @click="setViewDimension('2d')"
              >
                {{ phone ? "2D" : "2D 平面" }}
              </button>
              <button
                type="button"
                class="mode-pill"
                :class="{ active: viewDimension === '3d' }"
                data-view="3d"
                @click="setViewDimension('3d')"
              >
                {{ phone ? "3D" : "3D 视角" }}
              </button>
            </div>
            <div v-if="!phone" class="mode-switch" role="group" aria-label="编辑模式">
              <button
                type="button"
                class="mode-pill"
                :class="{ active: editMode === 'furniture' }"
                data-mode="furniture"
                @click="setEditMode('furniture')"
              >
                摆家具
              </button>
              <button
                type="button"
                class="mode-pill"
                :class="{ active: editMode === 'wall', disabled: viewDimension === '3d' }"
                :disabled="viewDimension === '3d'"
                :title="viewDimension === '3d' ? '请切回 2D 平面操作' : undefined"
                data-mode="wall"
                @click="setEditMode('wall')"
              >
                编辑墙体
              </button>
            </div>
            <div>
              <el-button size="small" data-testid="undo-btn" :disabled="!canUndo" @click="travel('undo')">撤销</el-button>
              <el-button size="small" data-testid="redo-btn" :disabled="!canRedo" @click="travel('redo')">重做</el-button>
            </div>
            <el-button
              v-if="!phone"
              size="small"
              data-testid="toggle-panel-btn"
              @click="togglePanel"
            >
              {{ panelCollapsed ? "展开面板" : "收起面板" }}
            </el-button>
            <el-button type="primary" size="small" :loading="saving" @click="requestSave">{{ saveText }}</el-button>
            <slot name="actions" />
          </div>
        </div>

        <div
          class="plan-stage"
          @input.capture="beginNumberInput"
          @keydown.up.capture="beginNumberInput"
          @keydown.down.capture="beginNumberInput"
          @keyup.up="endNumberInput"
          @keyup.down="endNumberInput"
          @change="endNumberInput"
          @focusout="endNumberInput"
          @mousedown.capture="holdNumberButton"
        >
          <aside
            v-if="editMode === 'furniture' && !panelCollapsed && (!phone || activeTab === 'add')"
            class="plan-catalog"
            data-testid="catalog-panel"
          >
            <div v-if="!phone" class="side-panel-header">
              <span class="side-panel-title">添加家具</span>
            </div>
            <div class="panel-body catalog-panel">
              <el-input
                v-model="catalogKeyword"
                size="small"
                clearable
                placeholder="搜索家具品类"
                class="catalog-search"
              />
              <div class="group-pills">
                <button
                  v-for="group in FURNITURE_GROUPS"
                  :key="group"
                  type="button"
                  class="group-pill"
                  :class="{ active: activeGroup === group }"
                  @click="activeGroup = group"
                >
                  {{ group }}
                </button>
              </div>
              <div class="catalog-grid">
                <button
                  v-for="entry in filteredCatalog"
                  :key="entry.id"
                  type="button"
                  class="catalog-card"
                  :class="{ active: placingCategoryId === entry.id }"
                  :data-category="entry.id"
                  @click="togglePlacing(entry.id)"
                >
                  <svg class="catalog-card-icon" :viewBox="entry.viewBox">
                    <image
                      v-if="entry.imageUrl"
                      :href="entry.imageUrl"
                      x="0"
                      y="0"
                      :width="entry.defaultWidth"
                      :height="entry.defaultDepth"
                      preserveAspectRatio="xMidYMid meet"
                    />
                    <template v-for="shape in entry.shapes" v-else :key="shape.key">
                      <rect
                        v-if="shape.kind === 'rect'"
                        :x="shape.x"
                        :y="shape.y"
                        :width="shape.width"
                        :height="shape.height"
                        :rx="shape.rx"
                        :ry="shape.rx"
                        :fill="shape.fill"
                        :stroke="entry.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <line
                        v-else-if="shape.kind === 'line'"
                        :x1="shape.x1"
                        :y1="shape.y1"
                        :x2="shape.x2"
                        :y2="shape.y2"
                        :stroke="entry.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <circle
                        v-else-if="shape.kind === 'circle'"
                        :cx="shape.cx"
                        :cy="shape.cy"
                        :r="shape.r"
                        :fill="shape.fill"
                        :stroke="entry.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <ellipse
                        v-else-if="shape.kind === 'ellipse'"
                        :cx="shape.cx"
                        :cy="shape.cy"
                        :rx="shape.rx"
                        :ry="shape.ry"
                        :fill="shape.fill"
                        :stroke="entry.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <polygon
                        v-else-if="shape.kind === 'polyline' && shape.closed"
                        :points="shape.points"
                        :fill="shape.fill"
                        :stroke="entry.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <polyline
                        v-else-if="shape.kind === 'polyline'"
                        :points="shape.points"
                        fill="none"
                        :stroke="entry.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                    </template>
                  </svg>
                  <span class="catalog-card-name">{{ entry.label }}</span>
                  <span class="catalog-card-size">{{ entry.defaultWidth }}×{{ entry.defaultDepth }}</span>
                </button>
                <p v-if="!filteredCatalog.length" class="catalog-empty">无匹配家具</p>
              </div>
            </div>
          </aside>

          <div class="canvas-shell" @pointerdown.capture="releaseInputFocus">
            <div v-if="placingEntry" class="placing-banner" data-testid="placing-banner">
              <span class="placing-banner-title">待放置：{{ placingEntry.label }}</span>
              <span class="placing-banner-hint">{{ placingOnWall ? "点击墙面放置" : "点击房间内放置" }}{{ isTouch ? "" : " · Esc 取消" }}</span>
              <button type="button" class="placing-banner-cancel" @click="cancelPlacing">取消</button>
            </div>
            <PlanScene3D
              v-if="viewDimension === '3d' && scene3dData"
              :scene-data="scene3dData"
              :selected-id="selectedId"
              :selected-wall-room-id="selectedWallRoom?.id ?? null"
              :selected-wall-face-keys="wallEditScope === 'face' && selectedWallRoom?.canEditFace ? selectedWallFaceKeys : null"
              :placing="placing3D"
              :move-target="moveTarget"
              :place-at="placeAt"
              :wall-mount-at="wallMountAt"
              :model-url="modelUrl"
              @select="onSelectFrom3D"
              @select-wall="onSelectWallFrom3D"
              @move="onMoveFrom3D"
              @place="onPlaceFrom3D"
            />
            <template v-else>
            <div v-if="editMode === 'wall' && drawingWall" class="placing-banner" data-testid="draw-wall-banner">
              <span class="placing-banner-title">{{ isTouch ? "按住拖动，画出一面墙" : drawStartPoint ? "确定墙体终点" : "确定墙体起点" }}</span>
              <span class="placing-banner-hint">
                {{ drawBannerHint }}
              </span>
              <button type="button" class="placing-banner-cancel" @click="cancelDrawingWall">取消</button>
            </div>

            <svg
              ref="canvasSvg"
              class="plan-canvas"
              :class="{
                placing: Boolean(placingEntry) || (editMode === 'wall' && drawingWall),
                panning: panMode || spacePressed || viewport.isPanning.value,
                grabbing: viewport.isPanning.value,
              }"
              :viewBox="viewport.viewBox.value"
              @wheel.prevent="onCanvasWheel"
              @pointerdown.capture="touch.down"
              @pointermove.capture="touch.move"
              @pointerup.capture="touch.up"
              @pointercancel.capture="touch.up"
              @pointerdown="onCanvasPointerDown"
              @pointermove="onCanvasPointerMove"
              @pointerup="endDrag"
              @pointercancel="endDrag"
              @pointerleave="clearGhost"
              @contextmenu="onCanvasContextMenu"
            >
              <defs>
                <pattern
                  id="layout-wood-grain"
                  patternUnits="userSpaceOnUse"
                  width="280"
                  height="90"
                  patternTransform="rotate(-6)"
                >
                  <rect width="280" height="90" fill="#f3e8d8" />
                  <path
                    d="M0 14 H280 M0 32 H280 M0 50 H280 M0 68 H280 M0 86 H280"
                    stroke="#e2d0b4"
                    stroke-width="4"
                    fill="none"
                  />
                </pattern>
                <pattern id="layout-tile-floor" patternUnits="userSpaceOnUse" width="220" height="220">
                  <rect width="220" height="220" fill="#f7f8f8" />
                  <path
                    d="M0 0 H220 M0 110 H220 M0 220 H220 M0 0 V220 M110 0 V220 M220 0 V220"
                    stroke="#e6e8e7"
                    stroke-width="6"
                    fill="none"
                  />
                </pattern>
              </defs>
              <g ref="canvasGroup" transform="scale(1,-1)">
                <rect
                  class="canvas-backdrop"
                  :x="canvas.grid.minX - 20000"
                  :y="canvas.grid.minY - 20000"
                  :width="canvas.grid.maxX - canvas.grid.minX + 40000"
                  :height="canvas.grid.maxY - canvas.grid.minY + 40000"
                  @pointerdown="onBackdropPointerDown"
                  @dblclick="onBackdropDoubleClick"
                />
                <line
                  v-for="(line, index) in gridLines.vertical"
                  :key="`gv-${index}`"
                  class="grid-line"
                  :x1="line.x1"
                  :y1="line.y1"
                  :x2="line.x2"
                  :y2="line.y2"
                />
                <line
                  v-for="(line, index) in gridLines.horizontal"
                  :key="`gh-${index}`"
                  class="grid-line"
                  :x1="line.x1"
                  :y1="line.y1"
                  :x2="line.x2"
                  :y2="line.y2"
                />

                <path
                  v-for="room in canvas.rooms"
                  :key="`floor-${room.id}`"
                  class="room-floor"
                  :d="room.path"
                  :fill="roomFill(room)"
                />
                <path
                  v-if="highlightedRoom"
                  class="room-highlight"
                  data-testid="room-highlight"
                  :d="highlightedRoom.path"
                />
                <path
                  v-for="wall in canvas.walls"
                  :key="`wall-${wall.id}`"
                  class="wall-fill"
                  :class="{
                    editable: editMode === 'wall',
                    selected: editMode === 'wall' && wall.id === selectedWallId,
                    virtual: wall.structure === 'virtual',
                    'low-wall': !!wall.lowWall,
                  }"
                  :data-wall-id="wall.id"
                  :d="wall.path"
                  :fill="wall.fill"
                  @pointerdown="onWallPointerDown($event, wall.id)"
                />
                <g v-if="editMode === 'wall' && selectedWallCanvas && !wallDragPreview" class="wall-selected-overlay">
                  <circle
                    :cx="selectedWallCanvas.ax"
                    :cy="selectedWallCanvas.ay"
                    :r="wallEndpointRadius"
                    class="wall-endpoint"
                    data-testid="wall-endpoint-a"
                    @pointerdown="onWallEndpointPointerDown($event, selectedWallCanvas.id, 'a')"
                  />
                  <circle
                    :cx="selectedWallCanvas.bx"
                    :cy="selectedWallCanvas.by"
                    :r="wallEndpointRadius"
                    class="wall-endpoint"
                    data-testid="wall-endpoint-b"
                    @pointerdown="onWallEndpointPointerDown($event, selectedWallCanvas.id, 'b')"
                  />
                </g>
                <g v-if="editMode === 'wall' && wallDragPreview" class="wall-draw-overlay" data-testid="wall-drag-preview">
                  <line
                    :x1="wallDragPreview.ax"
                    :y1="wallDragPreview.ay"
                    :x2="wallDragPreview.bx"
                    :y2="wallDragPreview.by"
                    class="wall-draw-preview"
                    :class="{ virtual: wallDragPreview.virtual }"
                    :stroke-width="wallDragPreview.virtual ? 44 : wallDragPreview.thickness"
                  />
                  <g
                    :transform="`translate(${(wallDragPreview.ax + wallDragPreview.bx) / 2} ${(wallDragPreview.ay + wallDragPreview.by) / 2}) scale(1,-1)`"
                  >
                    <text class="wall-draw-length" text-anchor="middle" dominant-baseline="middle">
                      {{ wallDragPreview.label }}
                    </text>
                  </g>
                  <circle :cx="wallDragPreview.ax" :cy="wallDragPreview.ay" r="85" class="wall-snap-dot active" />
                  <circle :cx="wallDragPreview.bx" :cy="wallDragPreview.by" r="85" class="wall-snap-dot active" />
                </g>
                <g v-if="editMode === 'wall' && drawingWall" class="wall-draw-overlay">
                  <line
                    v-if="drawStartPoint && wallCursorSnap"
                    :x1="drawStartPoint.x"
                    :y1="drawStartPoint.y"
                    :x2="wallCursorSnap.point.x"
                    :y2="wallCursorSnap.point.y"
                    class="wall-draw-preview"
                    :class="{ virtual: newWallStructure === 'virtual' }"
                    :stroke-width="newWallStructure === 'virtual' ? 40 : newWallThickness"
                  />
                  <g
                    v-if="drawStartPoint && wallCursorSnap && drawPreviewLength"
                    :transform="`translate(${(drawStartPoint.x + wallCursorSnap.point.x) / 2} ${(drawStartPoint.y + wallCursorSnap.point.y) / 2}) scale(1,-1)`"
                  >
                    <text class="wall-draw-length" text-anchor="middle" dominant-baseline="middle">
                      {{ drawPreviewLength }} mm
                    </text>
                  </g>
                  <circle
                    v-if="drawStartPoint"
                    :cx="drawStartPoint.x"
                    :cy="drawStartPoint.y"
                    r="85"
                    class="wall-snap-dot active"
                  />
                  <circle
                    v-if="wallCursorSnap"
                    :cx="wallCursorSnap.point.x"
                    :cy="wallCursorSnap.point.y"
                    r="80"
                    class="wall-snap-dot"
                    :class="{ snapped: wallCursorSnap.kind === 'node' || wallCursorSnap.kind === 'wall' }"
                  />
                </g>
                <path
                  v-for="pillar in canvas.pillars"
                  :key="`pillar-${pillar.id}`"
                  class="wall-fill"
                  :d="pillar.path"
                  :fill="pillar.fill"
                />
                <path
                  v-for="opening in canvas.openings"
                  :key="`clear-${opening.id}`"
                  class="opening-clear"
                  :d="opening.clearPath"
                />
                <path
                  v-for="opening in canvas.openings"
                  :key="`lines-${opening.id}`"
                  class="opening-line"
                  :d="opening.lines.join('')"
                  fill="none"
                />
                <path
                  v-for="opening in canvas.openings.filter((item) => item.arcPath)"
                  :key="`arc-${opening.id}`"
                  class="door-arc"
                  :d="opening.arcPath"
                  fill="none"
                />
                <path
                  v-for="opening in canvas.openings.filter((item) => item.leafPath)"
                  :key="`leaf-${opening.id}`"
                  class="door-leaf"
                  :d="opening.leafPath"
                  fill="none"
                />
                <path
                  v-for="dim in canvas.dimensions"
                  :key="`dim-line-${dim.id}`"
                  class="dim-line"
                  :d="dim.linePath"
                  fill="none"
                />
                <g
                  v-for="dim in canvas.dimensions"
                  :key="dim.id"
                  :transform="`translate(${dim.x} ${dim.y}) rotate(${dim.rotation}) scale(1,-1)`"
                >
                  <text class="dim-text" text-anchor="middle" dominant-baseline="middle">{{ dim.text }}</text>
                </g>

                <g
                  v-for="item in canvas.furniture"
                  :key="item.id"
                  class="plan-furniture"
                  :class="{
                    selected: editMode === 'furniture' && item.id === selectedId,
                    placing: Boolean(placingEntry),
                    dimmed: editMode === 'wall',
                  }"
                  :transform="`translate(${item.x} ${item.y}) rotate(${item.rotation})`"
                  :data-furniture-id="item.id"
                  @pointerdown="onFurniturePointerDown($event, item.id)"
                >
                  <rect
                    v-if="isWallMounted(item)"
                    class="plan-furniture-touch"
                    data-testid="wall-item-touch"
                    :x="-Math.max(item.width, minTouchMm) / 2"
                    :y="-Math.max(item.depth, minTouchMm) / 2"
                    :width="Math.max(item.width, minTouchMm)"
                    :height="Math.max(item.depth, minTouchMm)"
                  />
                  <rect
                    class="plan-furniture-hit"
                    :class="{
                      selected: item.id === selectedId,
                      outside: outsideFurnitureSet.has(item.id) || wallIssueIds.has(item.id),
                    }"
                    :x="-item.width / 2"
                    :y="-item.depth / 2"
                    :width="item.width"
                    :height="item.depth"
                  />
                  <g class="plan-furniture-symbol" :transform="`translate(${-item.width / 2} ${-item.depth / 2})`">
                    <image
                      v-if="item.imageUrl"
                      :href="item.imageUrl"
                      x="0"
                      y="0"
                      :width="item.width"
                      :height="item.depth"
                      :preserveAspectRatio="item.resizeMode === 'free' ? 'none' : 'xMidYMid meet'"
                      data-testid="custom-furniture-image"
                    />
                    <template v-for="shape in item.shapes" v-else :key="shape.key">
                      <rect
                        v-if="shape.kind === 'rect'"
                        :x="shape.x"
                        :y="shape.y"
                        :width="shape.width"
                        :height="shape.height"
                        :rx="shape.rx"
                        :ry="shape.rx"
                        :fill="shape.fill"
                        :stroke="item.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <line
                        v-else-if="shape.kind === 'line'"
                        :x1="shape.x1"
                        :y1="shape.y1"
                        :x2="shape.x2"
                        :y2="shape.y2"
                        :stroke="item.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <circle
                        v-else-if="shape.kind === 'circle'"
                        :cx="shape.cx"
                        :cy="shape.cy"
                        :r="shape.r"
                        :fill="shape.fill"
                        :stroke="item.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <ellipse
                        v-else-if="shape.kind === 'ellipse'"
                        :cx="shape.cx"
                        :cy="shape.cy"
                        :rx="shape.rx"
                        :ry="shape.ry"
                        :fill="shape.fill"
                        :stroke="item.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <polygon
                        v-else-if="shape.kind === 'polyline' && shape.closed"
                        :points="shape.points"
                        :fill="shape.fill"
                        :stroke="item.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <polyline
                        v-else-if="shape.kind === 'polyline'"
                        :points="shape.points"
                        fill="none"
                        :stroke="item.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                    </template>
                  </g>
                </g>

                <g
                  v-for="room in canvas.rooms"
                  :key="`label-${room.id}`"
                  class="room-label"
                  :class="{
                    placing: Boolean(placingEntry) || isDragging,
                    highlighted: room.id === highlightedRoomId,
                  }"
                  :data-room-id="room.id"
                  :transform="`translate(${room.labelX} ${room.labelY}) scale(1,-1)`"
                  @pointerdown.stop
                  @click.stop="openRoomEditor(room.id)"
                >
                  <text class="room-name" text-anchor="middle" dominant-baseline="auto" y="-20">{{ room.name }}</text>
                  <text class="room-area" text-anchor="middle" dominant-baseline="hanging" y="24">{{ room.areaText }}</text>
                </g>

                <g
                  v-if="selectedCanvasItem && !placingEntry && handlesFit"
                  class="scale-handles"
                  :transform="`translate(${selectedCanvasItem.x} ${selectedCanvasItem.y}) rotate(${selectedCanvasItem.rotation})`"
                >
                  <line
                    v-if="!isWallMounted(selectedCanvasItem)"
                    class="rotate-stem"
                    :class="{ outside: outsideFurnitureSet.has(selectedCanvasItem.id) }"
                    x1="0"
                    :y1="rotateHandle(selectedCanvasItem).stemStartY"
                    x2="0"
                    :y2="rotateHandle(selectedCanvasItem).cy - rotateHandle(selectedCanvasItem).r"
                  />
                  <g
                    v-if="!isWallMounted(selectedCanvasItem)"
                    class="rotate-handle"
                    :class="{
                      outside: outsideFurnitureSet.has(selectedCanvasItem.id),
                      dragging: isRotating,
                    }"
                    data-testid="rotate-handle"
                    :transform="`translate(0 ${rotateHandle(selectedCanvasItem).cy}) scale(1,-1)`"
                    @pointerdown.stop.prevent="startRotate($event, selectedCanvasItem.id)"
                  >
                    <title>拖拽旋转家具（按住 Shift 15° 步进，按住 Alt 取消吸附）</title>
                    <circle
                      class="rotate-handle-bg"
                      cx="0"
                      cy="0"
                      :r="rotateHandle(selectedCanvasItem).r"
                    />
                    <g
                      class="rotate-handle-icon"
                      data-testid="rotate-handle-icon"
                      :transform="`scale(${(rotateHandle(selectedCanvasItem).r * 1.48) / 24}) translate(-12 -12)`"
                    >
                      <path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8" />
                      <path d="M21 3v5h-5" />
                    </g>
                  </g>
                  <rect
                    v-for="handle in scaleHandles(selectedCanvasItem)"
                    :key="handle.key"
                    class="scale-handle"
                    :class="{
                      outside: outsideFurnitureSet.has(selectedCanvasItem.id),
                      'edge-handle': handle.edge,
                    }"
                    :data-testid="handle.edge ? `edge-scale-handle-${handle.key}` : `corner-scale-handle-${handle.key}`"
                    :x="handle.x"
                    :y="handle.y"
                    :width="handle.width"
                    :height="handle.height"
                    @pointerdown.stop.prevent="startScale($event, selectedCanvasItem.id, handle.key)"
                  />
                </g>

                <g
                  v-for="item in outsideFurnitureItems"
                  :key="`outside-badge-${item.id}`"
                  class="outside-badge"
                  :transform="`translate(${item.x} ${item.y}) scale(1,-1)`"
                >
                  <rect x="-340" y="-135" width="680" height="270" rx="54" class="outside-badge-bg" />
                  <text class="outside-badge-text" text-anchor="middle" dominant-baseline="central">房间外</text>
                </g>

                <g
                  v-if="rotatingBadge"
                  class="rotate-badge"
                  data-testid="rotate-badge"
                  :transform="`translate(${rotatingBadge.x} ${rotatingBadge.y}) scale(1,-1)`"
                >
                  <rect x="-250" y="-130" width="500" height="260" rx="54" class="rotate-badge-bg" />
                  <text class="rotate-badge-text" text-anchor="middle" dominant-baseline="central">
                    {{ rotatingBadge.angle }}°
                  </text>
                </g>

                <g
                  v-if="placingEntry && ghostPose"
                  class="placement-ghost"
                  :transform="`translate(${ghostPose.x} ${ghostPose.y}) rotate(${ghostPose.rotation})`"
                >
                  <rect
                    class="placement-ghost-box"
                    :class="ghostPose.valid ? 'valid' : 'invalid'"
                    :x="-placingEntry.defaultWidth / 2"
                    :y="-placingEntry.defaultDepth / 2"
                    :width="placingEntry.defaultWidth"
                    :height="placingEntry.defaultDepth"
                  />
                  <g
                    class="plan-furniture-symbol"
                    :transform="`translate(${-placingEntry.defaultWidth / 2} ${-placingEntry.defaultDepth / 2})`"
                  >
                    <image
                      v-if="placingEntry.imageUrl"
                      :href="placingEntry.imageUrl"
                      x="0"
                      y="0"
                      :width="placingEntry.defaultWidth"
                      :height="placingEntry.defaultDepth"
                      :preserveAspectRatio="placingEntry.resizeMode === 'free' ? 'none' : 'xMidYMid meet'"
                    />
                    <template v-for="shape in placingEntry.shapes" v-else :key="`ghost-${shape.key}`">
                      <rect
                        v-if="shape.kind === 'rect'"
                        :x="shape.x"
                        :y="shape.y"
                        :width="shape.width"
                        :height="shape.height"
                        :rx="shape.rx"
                        :ry="shape.rx"
                        :fill="shape.fill"
                        :stroke="placingEntry.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <line
                        v-else-if="shape.kind === 'line'"
                        :x1="shape.x1"
                        :y1="shape.y1"
                        :x2="shape.x2"
                        :y2="shape.y2"
                        :stroke="placingEntry.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <circle
                        v-else-if="shape.kind === 'circle'"
                        :cx="shape.cx"
                        :cy="shape.cy"
                        :r="shape.r"
                        :fill="shape.fill"
                        :stroke="placingEntry.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <ellipse
                        v-else-if="shape.kind === 'ellipse'"
                        :cx="shape.cx"
                        :cy="shape.cy"
                        :rx="shape.rx"
                        :ry="shape.ry"
                        :fill="shape.fill"
                        :stroke="placingEntry.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <polygon
                        v-else-if="shape.kind === 'polyline' && shape.closed"
                        :points="shape.points"
                        :fill="shape.fill"
                        :stroke="placingEntry.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <polyline
                        v-else-if="shape.kind === 'polyline'"
                        :points="shape.points"
                        fill="none"
                        :stroke="placingEntry.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                    </template>
                  </g>
                </g>
              </g>
            </svg>

            <div class="zoom-controls" data-testid="canvas-zoom-controls">
              <button
                type="button"
                class="zoom-btn zoom-pan-btn"
                data-testid="regenerate-layout-btn"
                :disabled="saving"
                title="按当前户型结构与房间用途重新生成自动布局"
                @click="handleRegenerateLayout"
              >
                重新生成布局
              </button>
              <button
                type="button"
                class="zoom-btn zoom-pan-btn"
                :class="{ active: panMode }"
                data-testid="pan-mode-btn"
                title="拖动画布 (或空白处左键直接拖动)"
                @click="togglePanMode"
              >
                拖动
              </button>
              <button
                type="button"
                class="zoom-btn"
                data-testid="zoom-out-btn"
                :disabled="!viewport.canZoomOut.value"
                title="缩小 (-)"
                @click="viewport.zoomOut()"
              >
                −
              </button>
              <button
                type="button"
                class="zoom-btn zoom-percent"
                data-testid="zoom-reset-btn"
                title="重置为 100% (0)"
                @click="viewport.resetView()"
              >
                {{ viewport.zoomPercent.value }}%
              </button>
              <button
                type="button"
                class="zoom-btn"
                data-testid="zoom-in-btn"
                :disabled="!viewport.canZoomIn.value"
                title="放大 (+)"
                @click="viewport.zoomIn()"
              >
                +
              </button>
            </div>
            </template>
          </div>

          <div v-if="phone" class="drawer-head">
            <div class="mode-switch" role="group" aria-label="编辑模式">
              <button
                type="button"
                class="mode-pill"
                :class="{ active: editMode === 'furniture' }"
                data-mode="furniture"
                @click="setEditMode('furniture')"
              >
                摆家具
              </button>
              <button
                type="button"
                class="mode-pill"
                :class="{ active: editMode === 'wall', disabled: viewDimension === '3d' }"
                :disabled="viewDimension === '3d'"
                :title="viewDimension === '3d' ? '请切回 2D 平面操作' : undefined"
                data-mode="wall"
                @click="setEditMode('wall')"
              >
                编辑墙体
              </button>
            </div>
            <el-button text size="small" data-testid="toggle-panel-btn" @click="togglePanel">
              {{ panelCollapsed ? "展开" : "收起" }}
            </el-button>
          </div>

          <div v-if="phone && editMode === 'furniture' && !panelCollapsed" class="panel-tabs mobile-panel-tabs" role="tablist">
            <button
              type="button"
              role="tab"
              class="panel-tab"
              :class="{ active: activeTab === 'add' }"
              :aria-selected="activeTab === 'add'"
              data-tab="add"
              @click="activeTab = 'add'"
            >
              添加家具
            </button>
            <button
              type="button"
              role="tab"
              class="panel-tab"
              :class="{ active: activeTab === 'selected' }"
              :aria-selected="activeTab === 'selected'"
              data-tab="selected"
              @click="activeTab = 'selected'"
            >
              {{ selectedWallRoom ? "已选墙面" : "已选家具" }}
            </button>
          </div>

          <aside v-if="viewDimension === '2d' && editMode === 'wall' && !panelCollapsed" class="plan-actions" data-testid="wall-editor-panel">
            <div class="panel-body wall-panel">
              <div class="wall-tool-section">
                <el-button
                  :type="drawingWall ? 'danger' : 'primary'"
                  size="small"
                  style="width: 100%"
                  data-testid="toggle-draw-wall"
                  @click="toggleDrawWall"
                >
                  {{ drawingWall ? "结束绘制" : "绘制墙体" }}
                </el-button>
                <div class="section-label">新建墙体类型</div>
                <div class="size-chip-grid">
                  <button
                    v-for="opt in WALL_TYPE_OPTIONS"
                    :key="opt.value"
                    type="button"
                    class="size-chip"
                    :class="{ active: newWallStructure === opt.value }"
                    :data-new-wall-type="opt.value"
                    @click="newWallStructure = opt.value"
                  >
                    {{ opt.label }}
                  </button>
                </div>
                <template v-if="newWallStructure !== 'virtual'">
                  <div class="section-label">默认厚度 (mm)</div>
                  <div class="size-chip-grid">
                    <button
                      v-for="thick in WALL_THICKNESS_PRESETS"
                      :key="thick"
                      type="button"
                      class="size-chip"
                      :class="{ active: newWallThickness === thick }"
                      @click="newWallThickness = thick"
                    >
                      {{ thick }}
                    </button>
                  </div>
                </template>
              </div>

              <div v-if="selectedWall && selectedWallCanvas" class="wall-selected-section" data-testid="selected-wall-panel">
                <div class="action-header">
                  <div class="selected-title-row">
                    <p class="selected-name">{{ wallTypeLabel(selectedWall.structure) }}</p>
                    <span class="mini-tag">{{ selectedWallCanvas.lengthMm }} mm</span>
                    <span v-if="selectedWallCanvas.lowWall" class="mini-tag" data-testid="low-wall-tag">
                      矮墙/窗台 {{ selectedWallCanvas.heightMm }} mm
                    </span>
                  </div>
                  <div v-if="selectedWallOpeningCount > 0" class="selected-meta-row">
                    <span class="mini-tag">附着 {{ selectedWallOpeningCount }} 个门窗</span>
                  </div>
                </div>

                <div class="section-label">墙体类型</div>
                <div class="size-chip-grid">
                  <button
                    v-for="opt in WALL_TYPE_OPTIONS"
                    :key="opt.value"
                    type="button"
                    class="size-chip"
                    :class="{ active: selectedWall.structure === opt.value }"
                    :data-wall-type="opt.value"
                    @click="updateSelectedWall({ structure: opt.value })"
                  >
                    {{ opt.label }}
                  </button>
                </div>

                <div v-if="selectedWall.structure !== 'virtual'" class="wall-prop-group">
                  <div class="section-label">墙体厚度 (mm)</div>
                  <div class="size-chip-grid">
                    <button
                      v-for="thick in WALL_THICKNESS_PRESETS"
                      :key="thick"
                      type="button"
                      class="size-chip"
                      :class="{ active: selectedWall.thickness === thick }"
                      :data-wall-thickness="thick"
                      @click="updateSelectedWall({ thickness: thick })"
                    >
                      {{ thick }}
                    </button>
                  </div>
                  <div class="free-size-row">
                    <span class="section-label">自定义</span>
                    <el-input-number
                      data-testid="wall-thickness-input"
                      :model-value="selectedWall.thickness"
                      :min="50"
                      :max="1000"
                      :step="10"
                      size="small"
                      controls-position="right"
                      @update:model-value="onWallThicknessInput"
                    />
                  </div>
                </div>

                <div class="free-size-row">
                  <span class="section-label">墙顶高度 (mm)</span>
                  <el-input-number
                    data-testid="wall-top-input"
                    :model-value="selectedWall.top"
                    :min="500"
                    :max="6000"
                    :step="100"
                    size="small"
                    controls-position="right"
                    @update:model-value="onWallTopInput"
                  />
                </div>

                <div class="action-danger-row">
                  <el-button
                    type="danger"
                    plain
                    size="small"
                    style="width: 100%"
                    data-testid="delete-wall-btn"
                    @click="removeSelectedWall"
                  >
                    删除墙体
                  </el-button>
                </div>
              </div>

              <div v-else class="selected-empty">
                <p class="selected-label">{{ isTouch ? "点按墙体可修改属性或拆除，点按房间名可修改名称。" : "点击画布上的墙体可修改属性或拆除，双击空间可修改名称。" }}</p>
              </div>
            </div>
          </aside>

          <aside
            v-else-if="editMode === 'furniture' && !panelCollapsed && (phone ? activeTab === 'selected' : Boolean(selected || selectedWallRoom))"
            class="plan-actions"
            :class="{ 'plan-actions-wide': !phone && Boolean(selected) && selectedTab === 'replace' }"
            data-testid="selected-panel"
          >
            <div class="panel-body selected-panel" :class="{ 'selected-panel-replace': Boolean(selected) && selectedTab === 'replace' }">
              <template v-if="selected">
                <div class="action-header">
                  <div class="selected-title-row">
                    <p class="selected-name">{{ selectedCanvasItem?.customName || labelOf(selected.categoryId) }}</p>
                    <div class="selected-header-actions">
                      <span class="mini-tag" :class="selected.origin === 'user' ? 'mini-tag-primary' : ''">
                        {{ selected.origin === "user" ? "手动添加" : "自动布局" }}
                      </span>
                      <button
                        v-if="!phone"
                        type="button"
                        class="panel-close-btn"
                        aria-label="取消选中"
                        title="取消选中"
                        @click="clearSelection"
                      >
                        ×
                      </button>
                    </div>
                  </div>
                  <div class="selected-meta-row">
                    <span class="selected-size">{{ selected.width }} × {{ selected.depth }} mm</span>
                    <span v-if="selectedCanvasItem?.imageUrl && !selectedIsWallMounted" class="mini-tag">
                      {{ selectedCanvasItem.resizeMode === "free" ? "自由拉伸" : "等比例" }}
                    </span>
                    <span class="mini-tag" :class="selectedRoomName ? '' : 'mini-tag-danger'">
                      {{ selectedRoomName || "房间外" }}
                    </span>
                    <span
                      v-for="text in selectedWallIssues"
                      :key="text"
                      class="mini-tag mini-tag-danger"
                      data-testid="selected-wall-issue"
                    >
                      {{ text }}
                    </span>
                  </div>
                </div>

                <div class="panel-tabs selected-sub-tabs" role="tablist" aria-label="家具操作页签">
                  <button
                    type="button"
                    role="tab"
                    class="panel-tab"
                    :class="{ active: selectedTab === 'adjust' }"
                    :aria-selected="selectedTab === 'adjust'"
                    data-testid="selected-tab-adjust"
                    @click="selectedTab = 'adjust'"
                  >
                    调整家具
                  </button>
                  <button
                    type="button"
                    role="tab"
                    class="panel-tab"
                    :class="{ active: selectedTab === 'replace' }"
                    :aria-selected="selectedTab === 'replace'"
                    data-testid="selected-tab-replace"
                    :disabled="viewDimension === '2d' && !canEditSelected"
                    @click="openReplaceTab"
                  >
                    替换家具
                  </button>
                </div>

                <div v-if="selectedTab === 'replace'" class="replace-tab-body">
                  <div
                    v-if="viewDimension === '3d'"
                    class="replace-section replace-section-full"
                    data-testid="replace-furniture-panel-3d"
                  >
                    <div class="replace-header-row">
                      <span class="section-label">选择 3D 家具</span>
                      <div class="replace-scope-switch" role="group" aria-label="换款范围">
                        <button
                          type="button"
                          class="scope-pill"
                          :class="{ active: replaceScope === 'same' }"
                          data-testid="replace-scope-same"
                          @click="replaceScope = 'same'"
                        >
                          同品类
                        </button>
                        <button
                          type="button"
                          class="scope-pill"
                          :class="{ active: replaceScope === 'all' }"
                          data-testid="replace-scope-all"
                          @click="replaceScope = 'all'"
                        >
                          全部
                        </button>
                      </div>
                    </div>
                    <el-input
                      v-model="replaceKeyword"
                      size="small"
                      clearable
                      placeholder="搜索 3D 家具库"
                      data-testid="replace-search-input"
                    />
                    <div class="catalog-grid replace-grid replace-grid-full">
                      <button
                        v-for="asset in replace3DAssetCandidates"
                        :key="asset.id"
                        type="button"
                        class="catalog-card replace-card"
                        :class="{ active: isCurrent3DAsset(asset) }"
                        :data-replace-3d-asset="asset.id"
                        @click="replaceSelectedWith3DAsset(asset)"
                      >
                        <span class="card-3d-badge">3D</span>
                        <img
                          v-if="asset.thumbnail_url"
                          :src="asset.thumbnail_url"
                          :alt="asset.name"
                          class="replace-card-thumb"
                        />
                        <span v-else class="replace-card-3d-placeholder">{{ asset.code }}</span>
                        <span class="catalog-card-name">{{ asset.name }}</span>
                        <span class="catalog-card-size">{{ asset.width_mm }}×{{ asset.depth_mm }}</span>
                      </button>
                      <p v-if="!replace3DAssetCandidates.length" class="catalog-empty">3D 家具库暂无匹配款式</p>
                    </div>
                  </div>

                  <div
                    v-else
                    class="replace-section replace-section-full"
                    data-testid="replace-furniture-panel-2d"
                  >
                    <div class="replace-header-row">
                      <span class="section-label">选择替换款式</span>
                      <div class="replace-scope-switch" role="group" aria-label="换款范围">
                        <button
                          type="button"
                          class="scope-pill"
                          :class="{ active: replaceScope === 'same' }"
                          data-testid="replace-scope-same"
                          @click="replaceScope = 'same'"
                        >
                          同品类
                        </button>
                        <button
                          type="button"
                          class="scope-pill"
                          :class="{ active: replaceScope === 'all' }"
                          data-testid="replace-scope-all"
                          @click="replaceScope = 'all'"
                        >
                          全部
                        </button>
                      </div>
                    </div>
                    <el-input
                      v-model="replaceKeyword"
                      size="small"
                      clearable
                      placeholder="搜索替换款式"
                      data-testid="replace-search-input"
                    />
                    <div v-if="replaceScope === 'all'" class="group-pills">
                      <button
                        v-for="group in FURNITURE_GROUPS"
                        :key="group"
                        type="button"
                        class="group-pill"
                        :class="{ active: replaceGroup === group }"
                        @click="replaceGroup = group"
                      >
                        {{ group }}
                      </button>
                    </div>
                    <div class="catalog-grid replace-grid replace-grid-full">
                      <button
                        v-for="entry in replaceCandidates"
                        :key="entry.id"
                        type="button"
                        class="catalog-card replace-card"
                        :class="{ active: isCurrentFurnitureEntry(entry) }"
                        :data-replace-entry="entry.id"
                        @click="replaceSelectedWith(entry)"
                      >
                        <span v-if="entry.modelGlbUrl" class="card-3d-badge">3D</span>
                        <svg class="replace-card-icon" :viewBox="entry.viewBox">
                          <image
                            v-if="entry.imageUrl"
                            :href="entry.imageUrl"
                            x="0"
                            y="0"
                            :width="entry.defaultWidth"
                            :height="entry.defaultDepth"
                            preserveAspectRatio="xMidYMid meet"
                          />
                          <template v-for="shape in entry.shapes" v-else :key="shape.key">
                            <rect
                              v-if="shape.kind === 'rect'"
                              :x="shape.x"
                              :y="shape.y"
                              :width="shape.width"
                              :height="shape.height"
                              :rx="shape.rx"
                              :ry="shape.rx"
                              :fill="shape.fill"
                              :stroke="entry.ink"
                              :stroke-width="shape.strokeWidth"
                            />
                            <line
                              v-else-if="shape.kind === 'line'"
                              :x1="shape.x1"
                              :y1="shape.y1"
                              :x2="shape.x2"
                              :y2="shape.y2"
                              :stroke="entry.ink"
                              :stroke-width="shape.strokeWidth"
                            />
                            <circle
                              v-else-if="shape.kind === 'circle'"
                              :cx="shape.cx"
                              :cy="shape.cy"
                              :r="shape.r"
                              :fill="shape.fill"
                              :stroke="entry.ink"
                              :stroke-width="shape.strokeWidth"
                            />
                            <ellipse
                              v-else-if="shape.kind === 'ellipse'"
                              :cx="shape.cx"
                              :cy="shape.cy"
                              :rx="shape.rx"
                              :ry="shape.ry"
                              :fill="shape.fill"
                              :stroke="entry.ink"
                              :stroke-width="shape.strokeWidth"
                            />
                            <polygon
                              v-else-if="shape.kind === 'polyline' && shape.closed"
                              :points="shape.points"
                              :fill="shape.fill"
                              :stroke="entry.ink"
                              :stroke-width="shape.strokeWidth"
                            />
                            <polyline
                              v-else-if="shape.kind === 'polyline'"
                              :points="shape.points"
                              fill="none"
                              :stroke="entry.ink"
                              :stroke-width="shape.strokeWidth"
                            />
                          </template>
                        </svg>
                        <span class="catalog-card-name">{{ entry.label }}</span>
                        <span class="catalog-card-size">{{ entry.defaultWidth }}×{{ entry.defaultDepth }}</span>
                      </button>
                      <p v-if="!replaceCandidates.length" class="catalog-empty">无匹配款式</p>
                    </div>
                  </div>
                </div>

                <div v-else class="adjust-tab-body" data-testid="adjust-furniture-panel">

                <div v-if="selectedIsWallMounted" class="free-size-controls" :class="{ 'is-disabled-block': !canEditSelected }" data-testid="wall-size-controls">
                  <div class="free-size-row">
                    <span class="section-label">宽 W</span>
                    <el-input-number
                      data-testid="wall-item-width-input"
                      :model-value="selected.width"
                      :min="selectedMinSize.width"
                      :max="MAX_SIDE"
                      :step="50"
                      size="small"
                      :disabled="!canEditSelected"
                      controls-position="right"
                      @update:model-value="onWallItemSizeInput($event, undefined)"
                    />
                  </div>
                  <div class="free-size-row">
                    <span class="section-label">高 H</span>
                    <el-input-number
                      data-testid="wall-item-height-input"
                      :model-value="selected.height"
                      :min="10"
                      :max="4000"
                      :step="50"
                      size="small"
                      :disabled="!canEditSelected"
                      controls-position="right"
                      @update:model-value="onWallItemSizeInput(undefined, $event)"
                    />
                  </div>
                  <div class="free-size-row">
                    <span class="section-label">离地高度 (mm)</span>
                    <el-input-number
                      data-testid="wall-item-elevation-input"
                      :model-value="selected.elevation ?? 0"
                      :min="0"
                      :max="4000"
                      :step="50"
                      size="small"
                      :disabled="!canEditSelected"
                      controls-position="right"
                      @update:model-value="onElevationInput"
                    />
                  </div>
                  <el-button
                    size="small"
                    data-testid="reset-elevation-btn"
                    :disabled="!canEditSelected || selected.elevation === defaultElevation(selected.categoryId)"
                    @click="resetElevation"
                  >
                    恢复默认高度
                  </el-button>
                </div>

                <div v-else-if="selectedCanvasItem?.resizeMode === 'free'" class="free-size-controls" :class="{ 'is-disabled-block': !canEditSelected }" data-testid="free-size-controls">
                  <div class="free-size-row">
                    <span class="section-label">宽 W</span>
                    <el-input-number
                      data-testid="free-width-input"
                      :model-value="selected.width"
                      :min="selectedMinSize.width"
                      :max="8000"
                      :step="50"
                      size="small"
                      :disabled="!canEditSelected"
                      controls-position="right"
                      @update:model-value="onFreeWidthInput"
                    />
                  </div>
                  <div class="free-size-row">
                    <span class="section-label">深 D</span>
                    <el-input-number
                      data-testid="free-depth-input"
                      :model-value="selected.depth"
                      :min="selectedMinSize.depth"
                      :max="8000"
                      :step="50"
                      size="small"
                      :disabled="!canEditSelected"
                      controls-position="right"
                      @update:model-value="onFreeDepthInput"
                    />
                  </div>
                </div>

                <div v-if="selectedSizeOptions.length > 1" class="size-presets" :class="{ 'is-disabled-block': !canEditSelected }">
                  <div class="section-label">标准尺码</div>
                  <div class="size-chip-grid">
                    <button
                      v-for="opt in selectedSizeOptions"
                      :key="`${opt.width}x${opt.depth}`"
                      type="button"
                      class="size-chip"
                      :class="{ active: selected.width === opt.width && selected.depth === opt.depth }"
                      :disabled="!canEditSelected"
                      @click="applyPresetSize(opt)"
                    >
                      {{ opt.width }}×{{ opt.depth }}
                    </button>
                  </div>
                </div>

                <div v-if="!selectedIsWallMounted" class="rotation-control" :class="{ 'is-disabled-block': !canEditSelected }">
                  <span class="section-label">旋转角度</span>
                  <div class="rotation-input-wrap">
                    <el-input-number
                      data-testid="rotation-input"
                      :model-value="selectedRotation"
                      :min="0"
                      :max="359"
                      :step="1"
                      size="small"
                      :disabled="!canEditSelected"
                      controls-position="right"
                      @update:model-value="onRotationInput"
                    />
                    <span class="rotation-unit">°</span>
                  </div>
                </div>

                <div class="action-grid">
                  <el-button size="small" :disabled="!canEditSelected || !canShrink" @click="scaleSelected(1 / 1.1)">缩小 (-10%)</el-button>
                  <el-button size="small" :disabled="!canEditSelected || !canGrow" @click="scaleSelected(1.1)">放大 (+10%)</el-button>
                  <el-button v-if="!selectedIsWallMounted" size="small" :disabled="!canEditSelected" @click="rotateSelected">旋转 90°</el-button>
                  <el-button size="small" :disabled="!canEditSelected || !selectedRoomName" @click="duplicateSelected">复制一件</el-button>
                </div>

                <el-button size="small" type="danger" plain class="full-width-btn" :disabled="!canEditSelected" @click="removeSelected">删除</el-button>

                <div v-if="phone" class="selected-footer">
                  <el-button size="small" class="full-width-btn" @click="activeTab = 'add'">+ 继续添加家具</el-button>
                </div>
                </div>
              </template>
              <template v-else-if="selectedWallRoom">
                <div class="action-header">
                  <div class="selected-title-row">
                    <p class="selected-name">{{ selectedWallRoom.name }}</p>
                    <button
                      v-if="!phone"
                      type="button"
                      class="panel-close-btn"
                      aria-label="取消选中"
                      title="取消选中"
                      @click="clearSelection"
                    >
                      ×
                    </button>
                  </div>
                  <div
                    v-if="selectedWallRoom.canEditFace"
                    class="wall-scope-switch"
                    role="group"
                    aria-label="墙面作用范围"
                    data-testid="wall-scope-switch"
                  >
                    <button
                      type="button"
                      class="wall-scope-btn"
                      :class="{ active: wallEditScope === 'face' }"
                      :aria-pressed="wallEditScope === 'face'"
                      data-wall-scope="face"
                      @click="wallEditScope = 'face'"
                    >
                      仅此墙面
                    </button>
                    <button
                      type="button"
                      class="wall-scope-btn"
                      :class="{ active: wallEditScope === 'room' }"
                      :aria-pressed="wallEditScope === 'room'"
                      data-wall-scope="room"
                      @click="wallEditScope = 'room'"
                    >
                      整间房
                    </button>
                  </div>
                </div>
                <div class="catalog-grid" data-testid="wall-material-panel">
                  <button
                    v-for="option in activeWallMaterialOptions"
                    :key="option.id ?? 'default'"
                    type="button"
                    class="catalog-card"
                    :class="{ active: selectedWallRoom.materialId === option.id }"
                    :aria-pressed="selectedWallRoom.materialId === option.id"
                    :data-wall-material="option.id ?? 'default'"
                    @click="setSelectedWallMaterial(option.id)"
                  >
                    <span
                      class="wall-material-swatch"
                      :class="{ 'is-grille': option.id?.startsWith('wall-grille') }"
                      :style="{ backgroundColor: option.color }"
                    />
                    <span class="catalog-card-name">{{ option.label }}</span>
                  </button>
                </div>
              </template>
              <div v-else class="selected-empty">
                <p class="selected-label">
                  {{ viewDimension === "3d" ? "点选家具或墙面进行编辑" : "点选画布中的家具以调整尺寸或角度" }}
                </p>
                <el-button size="small" @click="activeTab = 'add'">+ 添加家具</el-button>
              </div>
            </div>
          </aside>
        </div>
      </template>
    </div>

    <el-dialog
      v-model="roomEditorVisible"
      title="修改空间名称"
      width="400px"
      destroy-on-close
      @closed="editingRoomId = null"
    >
      <el-form label-position="top" @submit.prevent="confirmRoomEdit">
        <el-form-item label="空间名称">
          <el-select
            v-model="editingRoomName"
            filterable
            placeholder="请选择空间名称"
            style="width: 100%"
          >
            <el-option
              v-for="item in editingRoomOptions"
              :key="item.label"
              :label="item.label"
              :value="item.label"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="roomEditorVisible = false">取消</el-button>
        <el-button type="primary" size="small" :disabled="!editingRoomName.trim()" @click="confirmRoomEdit">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, toRef, watch } from "vue";
import { ElMessageBox } from "element-plus";
import {
  defaultElevation,
  isWallMounted,
  wallMaterialById,
  wallMaterialOf,
  wallMaterials,
  type LayoutDraft,
  type WallMountIssueKind,
  type WallSnapResult,
  type WallStructure,
  type WallUpdatePatch,
} from "@tonycc/plan-editor";
import {
  FURNITURE_GROUPS,
  buildFurnitureCatalog,
  filterFurnitureCatalog,
  type FurnitureCatalogEntry,
  type FurnitureGroup,
} from "./furnitureCatalog";
import {
  computeDragRotation,
  normalizeAngle,
  rotateHandleGeometry,
} from "./furnitureRotation";
import { planCanvas } from "./planCanvas";
import { PlanScene3D } from "./planScene3dLoader";
import {
  ASSET_PRESET_PREFIX,
  WINDOW_CURTAIN_ID_PREFIX,
  buildPlanScene3DData,
  type PlacingItem,
} from "./planScene3d";
import { buildRoomNameOptions, resolveRoomTypeForName } from "./roomOptions";
import type { StructureRoomFill } from "./structureCanvas";
import type {
  PlanFurniture3DAssetCatalogItem,
  PlanFurnitureCatalogItem,
  PlanFurnitureCatalogResponse,
} from "./types";
import { useCanvasViewport } from "./useCanvasViewport";
import { swallowClick } from "./swallowClick";
import { useTouchCanvas, type TouchAction } from "./useTouchCanvas";
import { useModelUrls } from "./useModelUrls";

defineOptions({ name: "PlanEditor" });

const props = withDefaults(defineProps<{
  draft: LayoutDraft;
  /** 固定标题；不传则显示方案名，并可修改。 */
  title?: string;
  /** 鼠标停在标题上时的说明。 */
  hint?: string;
  catalog: PlanFurnitureCatalogResponse;
  /** 在组件外改动 draft 后加 1，画布随之刷新。 */
  revision?: number;
  saving?: boolean;
  /** 保存结果等外部提示；每次传新对象，相同文字也会重新显示。 */
  message?: { type: "success" | "error"; text: string };
  /** 有家具在房间外或墙饰冲突时阻止保存；不传则只提示，仍触发 save。 */
  blockInvalidSave?: boolean;
  saveText?: string;
}>(), { saveText: "保存布局" });

defineSlots<{
  /** 工具栏最左侧，如返回按钮。 */
  leading?: () => unknown;
  /** 标题之后，如保存状态；手机上不显示。 */
  status?: () => unknown;
  /** 工具栏最右侧，保存按钮之后的主操作，如生成效果图。 */
  actions?: () => unknown;
}>();

const emit = defineEmits<{
  save: [];
  /** 用户改动了方案；拖动过程中会连续触发。 */
  change: [];
  /** 目录中的地址已失效，请重新获取并更新 catalog。 */
  refreshCatalog: [];
}>();

type PanelTab = "add" | "selected";
type EditMode = "furniture" | "wall";
type ViewDimension = "2d" | "3d";
type ReplaceScope = "same" | "all";
type WallEditScope = "face" | "room";

const DEFAULT_WALL_COLOR = "#ebe7df";
const WALL_MATERIAL_OPTIONS: readonly { id: string | null; label: string; color: string }[] = [
  { id: null, label: "默认", color: DEFAULT_WALL_COLOR },
  ...wallMaterials,
];

const WALL_TYPE_OPTIONS: readonly { value: WallStructure; label: string }[] = [
  { value: "partition", label: "隔断墙" },
  { value: "load_bearing", label: "承重墙" },
  { value: "virtual", label: "虚拟分区线" },
];
const WALL_THICKNESS_PRESETS = [120, 200, 240] as const;

const errorMessage = ref("");
const notice = ref("");
const draft = toRef(props, "draft");
const revision = ref(0);
const viewDimension = ref<ViewDimension>("2d");
const editMode = ref<EditMode>("furniture");
const selectedTab = ref<"adjust" | "replace">("adjust");
const replaceScope = ref<ReplaceScope>("same");
const replaceGroup = ref<FurnitureGroup>("全部");
const replaceKeyword = ref("");
const selectedId = ref<string | null>(null);
const selectedWallRoomId = ref<string | null>(null);
const selectedWallFaceKeys = ref<string[]>([]);
const wallEditScope = ref<WallEditScope>("face");
const selectedWallId = ref<string | null>(null);
const drawingWall = ref(false);
const drawStartPoint = ref<{ x: number; y: number } | null>(null);
const wallCursorSnap = ref<WallSnapResult | null>(null);
const newWallStructure = ref<WallStructure>("partition");
const newWallThickness = ref<number>(120);
const activeTab = ref<PanelTab>("add");
const panelCollapsed = ref(false);
const panMode = ref(false);
const canvasSvg = ref<SVGSVGElement | null>(null);
const canvasGroup = ref<SVGGElement | null>(null);
const canvasSize = ref({ width: 0, height: 0 });
const spacePressed = ref(false);
const wallDragPreview = ref<{
  ax: number;
  ay: number;
  bx: number;
  by: number;
  thickness: number;
  virtual: boolean;
  label: string;
} | null>(null);

const planName = computed(() => {
  revision.value;
  return draft.value.document.name;
});

/** 正在输入、尚未提交的方案名；画布重绘时不能用旧名覆盖它。 */
const typedName = ref<string | null>(null);

function renamePlan(event: Event) {
  const before = planName.value;
  draft.value.rename((event.target as HTMLInputElement).value);
  if (draft.value.document.name !== before) markChanged();
  typedName.value = null;
}

/** 画布内容变了：刷新画布并通知使用方。 */
function markChanged() {
  revision.value += 1;
  emit("change");
}

watch(() => props.revision, () => {
  revision.value += 1;
});

watch(
  () => props.message,
  (next, previous) => {
    if (previous?.type === "error" && errorMessage.value === previous.text) errorMessage.value = "";
    if (previous?.type === "success" && notice.value === previous.text) notice.value = "";
    if (next?.type === "error") errorMessage.value = next.text;
    if (next?.type === "success") notice.value = next.text;
  },
  { immediate: true },
);

const customCatalogItems = computed<PlanFurnitureCatalogItem[]>(() => props.catalog.items ?? []);
const assets3dItems = computed<PlanFurniture3DAssetCatalogItem[]>(() => props.catalog.assets_3d ?? []);
const { modelUrl, refreshIfExpired } = useModelUrls(() => props.catalog, () => emit("refreshCatalog"));
const assets3dById = computed(
  () => new Map(assets3dItems.value.map((asset) => [asset.id, asset])),
);
const customCatalogByPresetId = computed(() => {
  const map = new Map<string, PlanFurnitureCatalogItem>();
  for (const item of customCatalogItems.value) {
    if (item.source_kind !== "builtin") {
      map.set(item.preset_id, item);
    }
  }
  return map;
});
const builtinCatalogByCategory = computed(() => {
  const map = new Map<string, PlanFurnitureCatalogItem>();
  for (const item of customCatalogItems.value) {
    if (item.source_kind === "builtin") {
      map.set(item.semantic_category, item);
    }
  }
  return map;
});
const catalogEntries = computed(() => buildFurnitureCatalog(customCatalogItems.value));
const catalogEntryMap = computed(
  () => new Map(catalogEntries.value.map((entry) => [entry.id, entry])),
);
const activeGroup = ref<FurnitureGroup>("全部");
const catalogKeyword = ref("");
const placingCategoryId = ref<string | null>(null);
const ghostPoint = ref<{ x: number; y: number } | null>(null);
const roomEditorVisible = ref(false);
const editingRoomId = ref<string | null>(null);
const editingRoomName = ref("");
const highlightedRoomId = ref<string | null>(null);
const isDragging = ref(false);

type ScaleHandleKey = "nw" | "ne" | "sw" | "se" | "n" | "s" | "w" | "e";
type MoveDrag = { kind: "move"; id: string; dx: number; dy: number };
type ScaleDrag = {
  kind: "scale";
  id: string;
  handle: ScaleHandleKey;
  freeMode: boolean;
  startWidth: number;
  startDepth: number;
  startDist: number;
  startPoint: { x: number; y: number };
  startCenter: { x: number; y: number };
  /** 等比缩放时按指针到该点的距离计算比例。 */
  scaleOrigin: { x: number; y: number };
  /** 靠墙不动的一侧，0 表示两侧同时伸缩。 */
  fixed: { x: number; y: number };
};
type RotateDrag = {
  kind: "rotate";
  id: string;
  startRotation: number;
  startCenter: { x: number; y: number };
  startPoint: { x: number; y: number };
};
type WallMoveDrag = {
  kind: "wall-move";
  wallId: string;
  structure: WallStructure;
  thickness: number;
  ax: number;
  ay: number;
  bx: number;
  by: number;
  nx: number;
  ny: number;
  startPoint: { x: number; y: number };
  offsetMm: number;
  moved: boolean;
};
type WallEndpointDrag = {
  kind: "wall-endpoint";
  wallId: string;
  endpoint: "a" | "b";
  structure: WallStructure;
  thickness: number;
  fixedPoint: { x: number; y: number };
  currentPoint: { x: number; y: number };
  moved: boolean;
};
let drag: MoveDrag | ScaleDrag | RotateDrag | WallMoveDrag | WallEndpointDrag | null = null;
const isRotating = ref(false);
const rotatingBadge = ref<{ x: number; y: number; angle: number } | null>(null);

const filteredCatalog = computed(() =>
  filterFurnitureCatalog(catalogEntries.value, activeGroup.value, catalogKeyword.value),
);

const placingEntry = computed(() =>
  placingCategoryId.value ? catalogEntryMap.value.get(placingCategoryId.value) ?? null : null,
);

const placingOnWall = computed(() =>
  Boolean(placingEntry.value && isWallMounted({ categoryId: placingEntry.value.semanticCategory })),
);

const placing3D = computed<PlacingItem | null>(() => {
  const entry = placingEntry.value;
  if (!entry) return null;
  return {
    width: entry.defaultWidth,
    depth: entry.defaultDepth,
    height: entry.defaultHeight,
    isWallMounted: placingOnWall.value,
  };
});

const ghostPose = computed(() => {
  revision.value;
  const current = draft.value;
  const point = ghostPoint.value;
  const entry = placingEntry.value;
  if (!point || !entry) return null;
  if (placingOnWall.value) {
    const mounted = current.wallMountAt(point, { width: entry.defaultWidth, depth: entry.defaultDepth });
    return mounted ? { ...mounted, valid: true } : { ...point, rotation: 0, valid: false };
  }
  const spot = placeAt(point);
  return { ...(spot ?? point), rotation: 0, valid: Boolean(spot) };
});

const canvas = computed(() => {
  revision.value;
  return planCanvas(
    draft.value.document,
    customCatalogByPresetId.value,
    builtinCatalogByCategory.value,
    { includeVirtualWalls: editMode.value === "wall" },
    assets3dById.value,
  );
});

const baseViewBox = computed(() => canvas.value?.viewBox ?? null);
const viewport = useCanvasViewport(baseViewBox);

/** 窄屏：工具栏精简，侧栏改为画布下方的抽屉。 */
const phoneQuery = typeof matchMedia === "function" ? matchMedia("(max-width: 767px)") : null;
const phone = ref(phoneQuery?.matches ?? false);
const syncPhone = () => { phone.value = phoneQuery?.matches ?? false; };

const touch = useTouchCanvas({
  svg: canvasSvg,
  viewport,
  onDown: onTouchDown,
  onTap: onTouchTap,
  onRelease: onTouchRelease,
  onPinch: () => {
    finishDrag();
    undoTouchDrag();
    if (!drawFromTap) drawStartPoint.value = null;
    wallCursorSnap.value = null;
  },
});
const { isTouch } = touch;
/** 手指按下时选中的家具，双指缩放时用来还原。 */
let touchedItem: { id: string; before: string } | null = null;
const itemState = (id: string) => JSON.stringify(draft.value.document.furniture[id]);

function undoTouchDrag() {
  if (touchedItem && itemState(touchedItem.id) !== touchedItem.before) {
    draft.value.undo();
    revision.value += 1;
  }
  touchedItem = null;
}

/** 点按画布后展开侧栏；手机上抽屉会出现在手指下面。 */
function expandPanel() {
  if (phone.value && isTouch.value && panelCollapsed.value) swallowClick();
  panelCollapsed.value = false;
}

/** 手指按下时墙体起点已由上一次点按确定。 */
let drawFromTap = false;

const mmPerPixel = computed(() => viewport.worldPerPixel(canvasSize.value));

/** 触屏上家具显示得太小时，手柄会盖住家具，拖动变成缩放。 */
const handlesFit = computed(() => {
  const item = selectedCanvasItem.value;
  if (!item || !isTouch.value) return true;
  const side = isWallMounted(item) ? item.width : Math.min(item.width, item.depth);
  return side / mmPerPixel.value >= 72;
});

/** 触屏上端点按屏幕大小显示，缩小画面时仍能看清。 */
const wallEndpointRadius = computed(() => Math.max(95, isTouch.value ? 9 * mmPerPixel.value : 0));

const drawBannerHint = computed(() => {
  const length = drawPreviewLength.value ? `长度 ${drawPreviewLength.value} mm` : "";
  return isTouch.value ? length : `${length}${length ? " · " : ""}Esc 结束绘制`;
});

function distanceTo(item: { x: number; y: number; width: number; depth: number; rotation: number }, point: { x: number; y: number }) {
  const angle = (item.rotation * Math.PI) / 180;
  const dx = point.x - item.x;
  const dy = point.y - item.y;
  const alongX = Math.abs(dx * Math.cos(angle) + dy * Math.sin(angle)) - item.width / 2;
  const alongY = Math.abs(dy * Math.cos(angle) - dx * Math.sin(angle)) - item.depth / 2;
  return Math.hypot(Math.max(0, alongX), Math.max(0, alongY));
}

function distanceToSegment(point: { x: number; y: number }, line: { ax: number; ay: number; bx: number; by: number }) {
  const dx = line.bx - line.ax;
  const dy = line.by - line.ay;
  const t = Math.min(1, Math.max(0, ((point.x - line.ax) * dx + (point.y - line.ay) * dy) / (dx * dx + dy * dy || 1)));
  return Math.hypot(point.x - line.ax - t * dx, point.y - line.ay - t * dy);
}

/** 按住已选中的墙体；画面缩小后墙只有几个像素宽，手指落在附近也算。 */
function pressSelectedWall(event: PointerEvent, point: { x: number; y: number }): boolean {
  const wall = selectedWallCanvas.value;
  if (!wall) return false;
  const reach = 20 * mmPerPixel.value;
  // 短墙中间留出一段，用来移动整面墙。
  const endReach = Math.min(reach, Math.hypot(wall.bx - wall.ax, wall.by - wall.ay) / 3);
  const toA = Math.hypot(point.x - wall.ax, point.y - wall.ay);
  const toB = Math.hypot(point.x - wall.bx, point.y - wall.by);
  if (Math.min(toA, toB) <= endReach) onWallEndpointPointerDown(event, wall.id, toA <= toB ? "a" : "b");
  else if (distanceToSegment(point, wall) <= reach) onWallPointerDown(event, wall.id);
  else return false;
  return true;
}

/** 只有手柄和已选中的家具、墙体可以拖动，其余一律移动画面。 */
function onTouchDown(event: PointerEvent): TouchAction {
  if (drawingWall.value) {
    drawFromTap = Boolean(drawStartPoint.value);
    if (!drawFromTap) onCanvasPointerDown(event);
    return "own";
  }
  touchedItem = null;
  if (placingEntry.value || panMode.value) return "pan";
  const target = event.target as Element;
  const id = selectedId.value;
  if (id && draft.value.document.furniture[id]) touchedItem = { id, before: itemState(id) };
  if (target.closest(".scale-handle, .rotate-handle")) return "pass";
  const point = worldPoint(event);
  if (editMode.value === "wall") return point && pressSelectedWall(event, point) ? "own" : "pan";
  const item = id ? draft.value.document.furniture[id] : null;
  // 小件家具很难点准，手指落在附近也算；但正按着叠放的更小一件时不算。
  if (id && item && point && distanceTo(item, point) <= 20 * mmPerPixel.value && !smallerItemAt(point, item)) {
    startMove(event, id);
    return "own";
  }
  return "pan";
}

function smallerItemAt(point: { x: number; y: number }, than: { width: number; depth: number }) {
  return (canvas.value?.furniture ?? []).some((item) => item.width * item.depth < than.width * than.depth && distanceTo(item, point) === 0);
}

function onTouchRelease(event: PointerEvent, moved: boolean): boolean {
  if (!drawingWall.value) {
    if (moved) return true;
    // 没有移动，改按点按处理，可以选中旁边或叠放的另一件。
    finishDrag();
    return false;
  }
  if (!drawFromTap && !moved) return true;
  if (event.type === "pointerup") onCanvasPointerDown(event);
  // 墙太短等原因没有画成时，从头再画。
  drawStartPoint.value = null;
  wallCursorSnap.value = null;
  return true;
}

function onTouchTap(event: PointerEvent, target: Element) {
  if (panMode.value) return;
  if (placingEntry.value) {
    onCanvasPointerDown(event);
    if (!placingEntry.value) expandPanel();
    return;
  }
  const roomId = target.closest("[data-room-id]")?.getAttribute("data-room-id");
  if (roomId) {
    openRoomEditor(roomId);
    return;
  }
  const point = worldPoint(event);
  if (!point) return;
  const reach = 14 * mmPerPixel.value;
  highlightedRoomId.value = null;
  if (editMode.value === "wall") {
    selectedWallId.value = target.closest("[data-wall-id]")?.getAttribute("data-wall-id") ?? draft.value.wallAt(point, reach);
    if (selectedWallId.value) expandPanel();
    else highlightedRoomId.value = draft.value.roomAt(point);
    return;
  }
  const near = (canvas.value?.furniture ?? [])
    .map((item) => ({ id: item.id, distance: distanceTo(item, point), area: item.width * item.depth }))
    .filter(({ distance }) => distance <= reach)
    .sort((a, b) => a.distance - b.distance || a.area - b.area)[0];
  if (near) {
    selectedId.value = near.id;
    activeTab.value = "selected";
    expandPanel();
  } else {
    highlightedRoomId.value = draft.value.roomAt(point);
  }
}

let canvasObserver: ResizeObserver | null = null;
watch(canvasSvg, (svg) => {
  canvasObserver?.disconnect();
  canvasObserver = null;
  if (!svg || typeof ResizeObserver === "undefined") return;
  canvasObserver = new ResizeObserver(([entry]) => {
    canvasSize.value = { width: entry.contentRect.width, height: entry.contentRect.height };
  });
  canvasObserver.observe(svg);
});

function onCanvasWheel(event: WheelEvent) {
  viewport.handleWheel(event, canvasSvg.value);
}

const selectedWall = computed(() => {
  revision.value;
  if (!selectedWallId.value) return null;
  return draft.value.document.walls[selectedWallId.value] ?? null;
});

const selectedWallCanvas = computed(() => {
  if (!selectedWallId.value || !canvas.value) return null;
  return canvas.value.walls.find((wall) => wall.id === selectedWallId.value) ?? null;
});

const selectedWallOpeningCount = computed(() => {
  revision.value;
  if (!selectedWallId.value) return 0;
  return draft.value.wallOpenings(selectedWallId.value).length;
});

/** 数值框里有尚未记入历史的修改；此时也可以撤销，点按钮会先让输入框失焦。 */
const numberInputActive = ref(false);

const canUndo = computed(() => {
  revision.value;
  return draft.value.canUndo() || numberInputActive.value;
});

const canRedo = computed(() => {
  revision.value;
  return draft.value.canRedo();
});

const drawPreviewLength = computed(() => {
  if (!drawStartPoint.value || !wallCursorSnap.value) return 0;
  return Math.round(
    Math.hypot(
      wallCursorSnap.value.point.x - drawStartPoint.value.x,
      wallCursorSnap.value.point.y - drawStartPoint.value.y,
    ),
  );
});

function wallTypeLabel(structure: WallStructure): string {
  switch (structure) {
    case "load_bearing":
      return "承重墙";
    case "partition":
      return "隔断墙";
    case "virtual":
      return "虚拟分区线";
    default:
      return "普通墙体";
  }
}

function togglePanel() {
  panelCollapsed.value = !panelCollapsed.value;
}

function togglePanMode() {
  panMode.value = !panMode.value;
  if (panMode.value) {
    cancelPlacing();
    cancelDrawingWall();
  }
}

async function handleRegenerateLayout() {
  if (props.saving) return;
  try {
    await ElMessageBox.confirm(
      "重新生成布局将替换当前所有家具摆放（可通过撤销恢复），确认继续吗？",
      "重新生成布局",
      {
        confirmButtonText: "重新生成",
        cancelButtonText: "取消",
        type: "warning",
      },
    );
  } catch {
    return;
  }
  finishDrag();
  cancelPlacing();
  cancelDrawingWall();
  draft.value.regenerateLayout();
  selectedId.value = null;
  selectedWallId.value = null;
  errorMessage.value = "";
  markChanged();
}

function setEditMode(mode: EditMode) {
  if (editMode.value === mode) return;
  finishDrag();
  editMode.value = mode;
  panMode.value = false;
  errorMessage.value = "";
  highlightedRoomId.value = null;
  if (mode === "wall") {
    cancelPlacing();
    selectedId.value = null;
  } else {
    cancelDrawingWall();
    selectedWallId.value = null;
  }
}

function toggleDrawWall() {
  if (drawingWall.value) {
    cancelDrawingWall();
    return;
  }
  panMode.value = false;
  errorMessage.value = "";
  selectedWallId.value = null;
  highlightedRoomId.value = null;
  drawingWall.value = true;
  drawStartPoint.value = null;
  wallCursorSnap.value = null;
}

function cancelDrawingWall() {
  drawingWall.value = false;
  drawStartPoint.value = null;
  wallCursorSnap.value = null;
}

function updateSelectedWall(patch: WallUpdatePatch) {
  if (!selectedWallId.value) return;
  const nextId = draft.value.updateWall(selectedWallId.value, patch);
  if (!nextId) {
    errorMessage.value = "墙体参数无效，请检查厚度与高度设置。";
    return;
  }
  errorMessage.value = "";
  selectedWallId.value = nextId;
  markChanged();
}

function onWallThicknessInput(value: number | undefined) {
  if (value === undefined || !Number.isFinite(value)) return;
  updateSelectedWall({ thickness: value });
}

function onWallTopInput(value: number | undefined) {
  if (value === undefined || !Number.isFinite(value)) return;
  updateSelectedWall({ top: value });
}

async function removeSelectedWall() {
  const current = draft.value;
  const wallId = selectedWallId.value;
  if (!wallId) return;
  const wall = current.document.walls[wallId];
  if (!wall) return;
  const openingCount = current.wallOpenings(wallId).length;
  if (wall.structure === "load_bearing" || openingCount > 0) {
    const reasons: string[] = [];
    if (wall.structure === "load_bearing") reasons.push("该墙体标记为承重墙");
    if (openingCount > 0) reasons.push(`将同时移除附着其上的 ${openingCount} 个门窗洞口`);
    try {
      await ElMessageBox.confirm(
        `${reasons.join("，且")}。确认拆除这段墙体吗？`,
        "确认拆除墙体",
        {
          confirmButtonText: "确认拆除",
          cancelButtonText: "取消",
          type: "warning",
        },
      );
    } catch {
      return;
    }
  }
  if (current.removeWall(wallId)) {
    selectedWallId.value = null;
    errorMessage.value = "";
    markChanged();
  }
}

/** 画布会阻止默认的焦点切换；输入框不失焦的话，撤销快捷键会作用在输入框上。 */
function releaseInputFocus() {
  if (document.activeElement instanceof HTMLInputElement) document.activeElement.blur();
}

let numberButtonHeld = false;

/** 在数值框里连续输入、按住方向键或加减按钮时，画布实时更新，但合并为一步。 */
function beginNumberInput(event: Event) {
  if (!(event.target as Element).closest(".el-input-number")) return;
  numberInputActive.value = true;
  draft.value.beginChange();
}

function endNumberInput() {
  if (!numberInputActive.value || numberButtonHeld) return;
  numberInputActive.value = false;
  draft.value.endChange();
  revision.value += 1;
}

function holdNumberButton(event: MouseEvent) {
  const target = event.target as Element;
  if (event.button !== 0 || !target.closest(".el-input-number__increase, .el-input-number__decrease")) return;
  beginNumberInput(event);
  numberButtonHeld = true;
  window.addEventListener("mouseup", releaseNumberButton, { once: true });
}

function releaseNumberButton() {
  numberButtonHeld = false;
  endNumberInput();
}

function travel(direction: "undo" | "redo") {
  // 拖动或按住加减按钮途中撤销，会把后续的连续修改拆成很多步。
  if (drag || numberButtonHeld) return;
  if (!draft.value[direction]()) return;
  if (selectedWallId.value && !draft.value.document.walls[selectedWallId.value]) {
    selectedWallId.value = null;
  }
  if (selectedId.value && !draft.value.document.furniture[selectedId.value]) {
    selectedId.value = null;
  }
  errorMessage.value = "";
  notice.value = "";
  markChanged();
}

function setViewDimension(next: ViewDimension) {
  if (viewDimension.value === next) return;
  // 画布随后卸载，收不到松手事件。
  finishDrag();
  viewDimension.value = next;
  if (next === "3d") {
    refreshIfExpired();
    cancelPlacing();
    cancelDrawingWall();
    panMode.value = false;
    editMode.value = "furniture";
    replaceKeyword.value = "";
    replaceScope.value = "same";
    activeTab.value = "selected";
  } else {
    selectedTab.value = "adjust";
    selectedWallRoomId.value = null;
    selectedWallFaceKeys.value = [];
    if (selectedId.value?.startsWith(WINDOW_CURTAIN_ID_PREFIX)) {
      selectedId.value = null;
    }
  }
}

function onSelectFrom3D(id: string | null) {
  if (!id) return;
  selectedId.value = id;
  selectedWallRoomId.value = null;
  selectedWallFaceKeys.value = [];
  replaceKeyword.value = "";
  replaceScope.value = "same";
  selectedTab.value = "adjust";
  activeTab.value = "selected";
  expandPanel();
}

function onMoveFrom3D(id: string, point: { x: number; y: number }, elevation?: number) {
  if (!draft.value.document.furniture[id]) return;
  if (selectedId.value !== id) onSelectFrom3D(id);
  draft.value.beginChange();
  draft.value.move(id, point.x, point.y);
  if (elevation !== undefined) draft.value.setElevation(id, elevation);
  draft.value.endChange();
  markChanged();
}

const NO_ROOM_MESSAGE = "房间里放不下这件家具。";

/** 家具操作完成后刷新画布；房间放不下时方案不变，只提示。 */
function applyEdit(fits: boolean) {
  errorMessage.value = fits ? "" : NO_ROOM_MESSAGE;
  if (fits) markChanged();
  else revision.value += 1;
}

function onPlaceFrom3D(point: { x: number; y: number } | null, elevation?: number) {
  if (point) {
    placeFurniture(point, elevation);
    if (!placingEntry.value) expandPanel();
  }
  else errorMessage.value = placingOnWall.value ? "请点击墙面放置墙饰。" : "请点击房间内部区域放置家具。";
}

function moveTarget(id: string, point: { x: number; y: number }) {
  return draft.value.moveTarget(id, point) ?? null;
}

/** 正在放置的落地家具放到该点时的实际位置。 */
function placeAt(point: { x: number; y: number }) {
  const entry = placingEntry.value;
  if (!entry) return null;
  return draft.value.placeAt(point, {
    categoryId: entry.semanticCategory,
    width: entry.defaultWidth,
    depth: entry.defaultDepth,
    rotation: 0,
  });
}

function wallMountAt(point: { x: number; y: number }, size: { width: number; depth: number }) {
  return draft.value.wallMountAt(point, size) ?? null;
}

function onSelectWallFrom3D(roomId: string, faceKeys: string[] = []) {
  selectedId.value = null;
  selectedWallRoomId.value = roomId;
  selectedWallFaceKeys.value = faceKeys;
  wallEditScope.value = faceKeys.length > 0 ? "face" : "room";
  activeTab.value = "selected";
  panelCollapsed.value = false;
}

// 墙面与家具不同时选中，保存校验等处也会选中家具。
watch(selectedId, (id) => {
  if (id) {
    selectedWallRoomId.value = null;
    selectedWallFaceKeys.value = [];
  }
});

const selectedWallRoom = computed(() => {
  revision.value;
  const id = selectedWallRoomId.value;
  const room = id ? draft.value.document.rooms[id] : undefined;
  if (!id || !room) return null;
  const roomMaterial = wallMaterialOf(room);
  const roomMaterialId = roomMaterial?.id ?? null;
  const faceKeys = selectedWallFaceKeys.value.filter((key) => {
    const colon = key.lastIndexOf(":");
    return colon > 0 && Boolean(draft.value.document.walls[key.slice(0, colon)]);
  });
  const canEditFace = faceKeys.length > 0;
  const faceMaterialId = canEditFace
    ? (wallMaterialById(room.wallFaceMaterials?.[faceKeys[0]])?.id ?? null)
    : null;
  const materialId = wallEditScope.value === "face" && canEditFace ? faceMaterialId : roomMaterialId;
  return {
    id,
    name: room.name.trim() || "未命名房间",
    canEditFace,
    roomMaterialColor: roomMaterial?.color ?? DEFAULT_WALL_COLOR,
    materialId,
  };
});

const activeWallMaterialOptions = computed(() => {
  if (wallEditScope.value === "face" && selectedWallRoom.value?.canEditFace) {
    return [
      { id: null, label: "跟随房间", color: selectedWallRoom.value.roomMaterialColor },
      ...wallMaterials,
    ];
  }
  return WALL_MATERIAL_OPTIONS;
});

function setSelectedWallMaterial(materialId: string | null) {
  if (!selectedWallRoom.value) return;
  if (wallEditScope.value === "face" && selectedWallRoom.value.canEditFace) {
    draft.value.setWallFace(selectedWallRoom.value.id, selectedWallFaceKeys.value, materialId);
  } else {
    draft.value.setRoomWall(selectedWallRoom.value.id, materialId);
  }
  markChanged();
}

const scene3dData = computed(() => {
  revision.value;
  return buildPlanScene3DData(draft.value.document, {
    customByPresetId: customCatalogByPresetId.value,
    builtinByCategory: builtinCatalogByCategory.value,
    assets3d: assets3dItems.value,
    outsideFurnitureIds: outsideFurnitureSet.value,
  });
});

const selectedScene3DNode = computed(() => {
  if (!selectedId.value || !scene3dData.value) return null;
  return scene3dData.value.furniture.find((item) => item.id === selectedId.value) ?? null;
});

const replace3DAssetCandidates = computed(() => {
  const current = selected.value;
  if (!current) return [];
  const keyword = replaceKeyword.value.trim().toLowerCase();
  return assets3dItems.value.filter((asset) => {
    // 没有对应类别的资产换上后仍是原类别，效果图会按原类别描述，因此不提供更换
    if (!asset.replace_category) return false;
    if (replaceScope.value === "same" && asset.replace_category !== current.categoryId) {
      return false;
    }
    if (!keyword) return true;
    return (
      asset.name.toLowerCase().includes(keyword) ||
      asset.code.toLowerCase().includes(keyword) ||
      asset.semantic_category.toLowerCase().includes(keyword)
    );
  });
});

function isCurrent3DAsset(asset: PlanFurniture3DAssetCatalogItem): boolean {
  return selectedScene3DNode.value?.resolvedAsset3DId === asset.id;
}

function replaceSelectedWith3DAsset(asset: PlanFurniture3DAssetCatalogItem) {
  if (!selectedId.value || !selected.value || !asset.replace_category) return;
  const virtualCurtain = selectedScene3DNode.value;
  if (virtualCurtain?.isVirtualWindowCurtain) {
    const createdId = draft.value.add(
      asset.replace_category,
      {
        x: virtualCurtain.planXMm ?? Math.round(virtualCurtain.position.x * 1000),
        y: virtualCurtain.planYMm ?? Math.round(-virtualCurtain.position.z * 1000),
      },
      {
        width: Math.round(virtualCurtain.width * 1000),
        depth: Math.min(280, Math.max(80, asset.depth_mm || 140)),
        height: Math.round(virtualCurtain.height * 1000),
        rotation: virtualCurtain.planRotationDeg ?? 0,
        presetId: `${ASSET_PRESET_PREFIX}${asset.id}`,
      },
    );
    if (!createdId) {
      errorMessage.value = "无法在该窗户室内侧落位窗帘，请在 2D 视图调整房间边界后重试。";
      return;
    }
    selectedId.value = createdId;
    errorMessage.value = "";
    notice.value = `已更换为「${asset.name}」`;
    markChanged();
    return;
  }
  const changed = draft.value.replace(selectedId.value, {
    categoryId: asset.replace_category,
    presetId: `${ASSET_PRESET_PREFIX}${asset.id}`,
    width: asset.width_mm,
    depth: asset.depth_mm,
    height: asset.height_mm,
  });
  if (!changed) {
    if (!isCurrent3DAsset(asset)) errorMessage.value = NO_ROOM_MESSAGE;
    return;
  }
  errorMessage.value = "";
  notice.value = `已更换为「${asset.name}」`;
  markChanged();
}

function clearSelection() {
  selectedId.value = null;
  selectedWallRoomId.value = null;
  selectedWallFaceKeys.value = [];
  selectedTab.value = "adjust";
  if (phone.value) activeTab.value = "add";
}

function openReplaceTab() {
  const current = selected.value;
  if (!current) return;
  cancelPlacing();
  if (selectedTab.value !== "replace") {
    replaceKeyword.value = "";
    replaceGroup.value = "全部";
    if (viewDimension.value === "3d") {
      const sameCount = assets3dItems.value.filter(
        (asset) => asset.replace_category === current.categoryId,
      ).length;
      replaceScope.value = sameCount > 1 ? "same" : "all";
    } else {
      const sameCount = catalogEntries.value.filter(
        (entry) => entry.semanticCategory === current.categoryId,
      ).length;
      replaceScope.value = sameCount > 1 ? "same" : "all";
    }
    selectedTab.value = "replace";
  }
}

watch(selectedId, () => {
  selectedTab.value = "adjust";
  replaceKeyword.value = "";
  replaceGroup.value = "全部";
});

const replaceCandidates = computed(() => {
  const current = selected.value;
  if (!current) return [];
  const keyword = replaceKeyword.value.trim().toLowerCase();
  return catalogEntries.value.filter((entry) => {
    if (replaceScope.value === "same" && entry.semanticCategory !== current.categoryId) {
      return false;
    }
    if (replaceScope.value === "all" && replaceGroup.value !== "全部" && entry.group !== replaceGroup.value) {
      return false;
    }
    if (!keyword) return true;
    return (
      entry.label.toLowerCase().includes(keyword) ||
      entry.semanticCategory.toLowerCase().includes(keyword)
    );
  });
});

function isCurrentFurnitureEntry(entry: FurnitureCatalogEntry): boolean {
  const current = selected.value;
  if (!current) return false;
  return current.presetId === entry.presetId && current.categoryId === entry.semanticCategory;
}

function replaceSelectedWith(entry: FurnitureCatalogEntry) {
  if (!selectedId.value) return;
  const changed = draft.value.replace(selectedId.value, {
    categoryId: entry.semanticCategory,
    presetId: entry.presetId,
    width: entry.defaultWidth,
    depth: entry.defaultDepth,
    height: entry.defaultHeight,
  });
  if (!changed) {
    if (!isCurrentFurnitureEntry(entry)) errorMessage.value = NO_ROOM_MESSAGE;
    return;
  }
  errorMessage.value = "";
  notice.value = `已替换为「${entry.label}」`;
  markChanged();
}

const furnitureCount = computed(() => {
  revision.value;
  return Object.keys(draft.value.document.furniture).length;
});

const outsideFurnitureIds = computed(() => {
  revision.value;
  const current = draft.value;
  const ids: string[] = [];
  for (const [id, item] of Object.entries(current.document.furniture)) {
    if (!current.roomAt(item)) ids.push(id);
  }
  return ids;
});

const outsideFurnitureSet = computed(() => new Set(outsideFurnitureIds.value));

const outsideFurnitureItems = computed(() => {
  const model = canvas.value;
  if (!model || !outsideFurnitureSet.value.size) return [];
  return model.furniture.filter((item) => outsideFurnitureSet.value.has(item.id));
});

const WALL_ISSUE_LABELS: Record<WallMountIssueKind, string> = {
  detached: "未靠墙",
  opening: "与门窗冲突",
  beam: "与低梁冲突",
  overflow: "超出墙面",
  overlap: "墙饰重叠",
};

const wallIssues = computed(() => {
  revision.value;
  return draft.value.wallMountIssues() ?? [];
});

const wallIssueIds = computed(() => new Set(wallIssues.value.map((issue) => issue.furnitureId)));

function wallIssueTexts(id: string | null): string[] {
  return wallIssues.value
    .filter((issue) => issue.furnitureId === id)
    .map((issue) => WALL_ISSUE_LABELS[issue.kind]);
}

const selectedWallIssues = computed(() => wallIssueTexts(selectedId.value));

const gridLines = computed(() => {
  const model = canvas.value;
  if (!model) {
    return {
      vertical: [] as { x1: number; y1: number; x2: number; y2: number }[],
      horizontal: [] as { x1: number; y1: number; x2: number; y2: number }[],
    };
  }
  const { minX, minY, maxX, maxY, step } = model.grid;
  const vertical = [];
  const horizontal = [];
  const startX = Math.floor(minX / step) * step;
  const startY = Math.floor(minY / step) * step;
  for (let x = startX; x <= maxX + step; x += step) {
    vertical.push({ x1: x, y1: minY, x2: x, y2: maxY });
  }
  for (let y = startY; y <= maxY + step; y += step) {
    horizontal.push({ x1: minX, y1: y, x2: maxX, y2: y });
  }
  return { vertical, horizontal };
});

function roomFill(room: StructureRoomFill): string {
  if (room.wood) return "url(#layout-wood-grain)";
  if (room.tile) return "url(#layout-tile-floor)";
  return room.fill;
}

const selectedMinSize = computed(() => {
  revision.value;
  return selectedId.value
    ? draft.value.minSize(selectedId.value)
    : { width: 200, depth: 200 };
});

const selected = computed(() => {
  revision.value;
  if (!selectedId.value) return null;
  const persisted = draft.value.document.furniture[selectedId.value];
  if (persisted) return persisted;
  const virtualNode = selectedScene3DNode.value;
  if (virtualNode?.isVirtualWindowCurtain) {
    return {
      categoryId: virtualNode.categoryId,
      presetId: virtualNode.presetId,
      x: virtualNode.planXMm ?? Math.round(virtualNode.position.x * 1000),
      y: virtualNode.planYMm ?? Math.round(-virtualNode.position.z * 1000),
      rotation: virtualNode.planRotationDeg ?? 0,
      width: Math.round(virtualNode.width * 1000),
      depth: Math.round(virtualNode.depth * 1000),
      height: Math.round(virtualNode.height * 1000),
      locked: false,
      origin: "auto" as const,
    };
  }
  return null;
});

/** 窗户自动生成的窗帘换款后才成为家具，此前不能编辑。 */
const canEditSelected = computed(() => {
  revision.value;
  return Boolean(selectedId.value && draft.value.document.furniture[selectedId.value]);
});

const selectedCanvasItem = computed(() => {
  if (!selectedId.value || !canvas.value) return null;
  return canvas.value.furniture.find((item) => item.id === selectedId.value) ?? null;
});

const selectedIsWallMounted = computed(() => Boolean(selected.value && isWallMounted(selected.value)));

/** 墙饰只有几十毫米厚，点击区域按屏幕 12px 折算成图纸尺寸。 */
const MIN_TOUCH_PX = 12;
const minTouchMm = computed(() => (isTouch.value ? 26 : MIN_TOUCH_PX) * mmPerPixel.value);

const highlightedRoom = computed(() => {
  if (!highlightedRoomId.value || !canvas.value) return null;
  return canvas.value.rooms.find((room) => room.id === highlightedRoomId.value) ?? null;
});

const selectedRoomName = computed(() => {
  revision.value;
  const current = draft.value;
  const item = selected.value;
  if (!item) return null;
  const roomId = current.roomAt(item);
  if (!roomId) return null;
  return current.document.rooms[roomId]?.name || roomId;
});

const selectedSizeOptions = computed(() => {
  revision.value;
  if (!selectedId.value) return [];
  return draft.value.sizeOptions(selectedId.value);
});

const selectedRotation = computed(() => (selected.value ? normalizeAngle(selected.value.rotation) : 0));

const editingRoomOptions = computed(() => {
  const currentType = editingRoomId.value
    ? draft.value.document.rooms[editingRoomId.value]?.type ?? "unknown"
    : "unknown";
  return buildRoomNameOptions(editingRoomName.value, currentType);
});

function openRoomEditor(roomId: string) {
  if (placingEntry.value || drag) return;
  const room = draft.value.document.rooms[roomId];
  if (!room) return;
  selectedId.value = null;
  highlightedRoomId.value = roomId;
  editingRoomId.value = roomId;
  editingRoomName.value = room.name;
  roomEditorVisible.value = true;
}

function applyRoomRename(roomId: string, nextName: string) {
  const current = draft.value;
  const room = current.document.rooms[roomId];
  if (!room) return;
  const trimmed = nextName.trim();
  if (!trimmed) return;
  const nextType = resolveRoomTypeForName(trimmed, room.type);
  current.renameRoom(roomId, trimmed, nextType);
  markChanged();
}

function confirmRoomEdit() {
  if (!editingRoomId.value) return;
  applyRoomRename(editingRoomId.value, editingRoomName.value);
  roomEditorVisible.value = false;
}

const MAX_SIDE = 8000;

const canShrink = computed(() => {
  if (!selected.value) return false;
  if (selectedIsWallMounted.value) return selected.value.width > selectedMinSize.value.width;
  return Math.min(selected.value.width, selected.value.depth) > 200;
});

const canGrow = computed(() => {
  if (!selected.value) return false;
  return Math.max(selected.value.width, selected.value.depth) < MAX_SIDE;
});

const labels = computed(() => {
  const map = new Map<string, string>();
  for (const category of draft.value.categories() ?? []) map.set(category.id, category.label);
  return map;
});

function labelOf(categoryId: string): string {
  return labels.value.get(categoryId) ?? categoryId;
}

function togglePlacing(categoryId: string) {
  errorMessage.value = "";
  highlightedRoomId.value = null;
  panMode.value = false;
  if (placingCategoryId.value === categoryId) {
    cancelPlacing();
    return;
  }
  placingCategoryId.value = categoryId;
  ghostPoint.value = null;
  // 手机上抽屉会挡住画布，放好后再展开。
  if (phone.value) panelCollapsed.value = true;
}

function cancelPlacing() {
  placingCategoryId.value = null;
  ghostPoint.value = null;
}

function clearGhost() {
  ghostPoint.value = null;
  wallCursorSnap.value = null;
}

function onWindowKeyDown(event: KeyboardEvent) {
  const isTyping =
    event.target instanceof HTMLInputElement
    || event.target instanceof HTMLTextAreaElement
    || (event.target instanceof HTMLElement && event.target.isContentEditable);
  if (event.key === "Escape") {
    if (placingCategoryId.value) cancelPlacing();
    if (drawingWall.value) cancelDrawingWall();
    if (panMode.value) panMode.value = false;
    return;
  }
  if (isTyping) return;
  const redoKey = event.key.toLowerCase() === "y" && event.ctrlKey;
  if ((event.metaKey || event.ctrlKey) && !event.altKey && (redoKey || event.key.toLowerCase() === "z")) {
    const inDialog = event.target instanceof Element && event.target.closest(".el-overlay");
    if (props.saving || inDialog) return;
    event.preventDefault();
    travel(redoKey || event.shiftKey ? "redo" : "undo");
    return;
  }
  if (event.code === "Space") {
    event.preventDefault();
    spacePressed.value = true;
    return;
  }
  if (event.key === "+" || event.key === "=") {
    event.preventDefault();
    viewport.zoomIn();
    return;
  }
  if (event.key === "-" || event.key === "_") {
    event.preventDefault();
    viewport.zoomOut();
    return;
  }
  if (event.key === "0") {
    event.preventDefault();
    viewport.resetView();
    return;
  }
  if (
    !props.saving
    && editMode.value === "wall"
    && selectedWallId.value
    && (event.key === "Delete" || event.key === "Backspace")
  ) {
    event.preventDefault();
    void removeSelectedWall();
  }
}

function onWindowKeyUp(event: KeyboardEvent) {
  if (event.code === "Space") {
    spacePressed.value = false;
  }
}

function onCanvasContextMenu(event: MouseEvent) {
  if (placingCategoryId.value) {
    event.preventDefault();
    cancelPlacing();
    return;
  }
  if (drawingWall.value) {
    event.preventDefault();
    cancelDrawingWall();
  }
}

function requestSave() {
  finishDrag();
  errorMessage.value = "";
  notice.value = "";
  if (!revealInvalidFurniture() || !props.blockInvalidSave) emit("save");
}

/** 有家具在房间外或墙饰冲突时，选中第一件并提示。 */
function revealInvalidFurniture(): boolean {
  if (outsideFurnitureIds.value.length > 0) {
    selectedId.value = outsideFurnitureIds.value[0];
    activeTab.value = "selected";
    errorMessage.value = props.blockInvalidSave
      ? `有 ${outsideFurnitureIds.value.length} 件家具落在房间外，请拖回房间内后再保存。`
      : `有 ${outsideFurnitureIds.value.length} 件家具落在房间外，请拖回房间内。`;
    return true;
  }
  if (wallIssueIds.value.size > 0) {
    const [firstId] = wallIssueIds.value;
    setEditMode("furniture");
    selectedId.value = firstId;
    activeTab.value = "selected";
    errorMessage.value = `有 ${wallIssueIds.value.size} 件墙饰需要调整，已选中第一件：${wallIssueTexts(firstId).join("、")}。`;
    return true;
  }
  return false;
}

function worldPoint(event: MouseEvent): { x: number; y: number } | null {
  const matrix = canvasGroup.value?.getScreenCTM();
  if (!matrix) return null;
  const inv = matrix.inverse();
  if (typeof DOMPoint === "function") {
    const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(inv);
    return { x: point.x, y: point.y };
  }
  return {
    x: event.clientX * inv.a + event.clientY * inv.c + inv.e,
    y: event.clientX * inv.b + event.clientY * inv.d + inv.f,
  };
}

function scaleHandles(item: {
  categoryId: string;
  width: number;
  depth: number;
  resizeMode?: "proportional" | "free";
}) {
  if (isWallMounted(item)) {
    // 墙饰厚度固定，只保留左右两端的宽度手柄。
    const side = isTouch.value ? minTouchMm.value : Math.min(120, Math.max(minTouchMm.value, 60));
    return ([["w", -1], ["e", 1]] as const).map(([key, direction]) => ({
      key: key as ScaleHandleKey,
      x: (direction * item.width) / 2 - side / 2,
      y: -side / 2,
      width: side,
      height: side,
      edge: true,
    }));
  }
  const size = Math.max(isTouch.value ? minTouchMm.value : 0, 90, Math.min(160, Math.min(item.width, item.depth) * 0.12));
  const hx = item.width / 2;
  const hy = item.depth / 2;
  const half = size / 2;
  const handles: {
    key: ScaleHandleKey;
    x: number;
    y: number;
    width: number;
    height: number;
    edge: boolean;
  }[] = [
    { key: "nw", x: -hx - half, y: -hy - half, width: size, height: size, edge: false },
    { key: "ne", x: hx - half, y: -hy - half, width: size, height: size, edge: false },
    { key: "sw", x: -hx - half, y: hy - half, width: size, height: size, edge: false },
    { key: "se", x: hx - half, y: hy - half, width: size, height: size, edge: false },
  ];
  if (item.resizeMode === "free") {
    const barLong = Math.max(140, Math.min(240, Math.min(item.width, item.depth) * 0.24));
    const barThick = Math.max(70, Math.min(110, size * 0.75));
    handles.push(
      { key: "n", x: -barLong / 2, y: -hy - barThick / 2, width: barLong, height: barThick, edge: true },
      { key: "s", x: -barLong / 2, y: hy - barThick / 2, width: barLong, height: barThick, edge: true },
      { key: "w", x: -hx - barThick / 2, y: -barLong / 2, width: barThick, height: barLong, edge: true },
      { key: "e", x: hx - barThick / 2, y: -barLong / 2, width: barThick, height: barLong, edge: true },
    );
  }
  return handles;
}

function rotateHandle(item: { width: number; depth: number }) {
  return rotateHandleGeometry(item, isTouch.value ? minTouchMm.value / 2 : 0);
}

function onWallPointerDown(event: PointerEvent, wallId: string) {
  if (editMode.value !== "wall" || drawingWall.value) return;
  if (event.button === 1 || (event.button === 0 && (spacePressed.value || panMode.value))) return;
  if (event.button !== 0) return;
  event.stopPropagation();
  event.preventDefault();
  highlightedRoomId.value = null;
  selectedWallId.value = wallId;
  const current = draft.value;
  const wall = current.document.walls[wallId];
  const point = worldPoint(event);
  if (!wall || !point) return;
  const a = current.document.nodes[wall.a];
  const b = current.document.nodes[wall.b];
  if (!a || !b) return;
  const len = Math.hypot(b.x - a.x, b.y - a.y);
  if (len <= 1e-6) return;
  const ux = (b.x - a.x) / len;
  const uy = (b.y - a.y) / len;
  drag = {
    kind: "wall-move",
    wallId,
    structure: wall.structure,
    thickness: wall.thickness,
    ax: a.x,
    ay: a.y,
    bx: b.x,
    by: b.y,
    nx: -uy,
    ny: ux,
    startPoint: point,
    offsetMm: 0,
    moved: false,
  };
  isDragging.value = true;
  (event.currentTarget as Element).setPointerCapture?.(event.pointerId);
}

function onWallEndpointPointerDown(event: PointerEvent, wallId: string, endpoint: "a" | "b") {
  if (editMode.value !== "wall" || drawingWall.value) return;
  if (event.button !== 0 || spacePressed.value || panMode.value) return;
  event.stopPropagation();
  event.preventDefault();
  const current = draft.value;
  const wall = current.document.walls[wallId];
  if (!wall) return;
  const fixedNode = current.document.nodes[endpoint === "a" ? wall.b : wall.a];
  const movingNode = current.document.nodes[endpoint === "a" ? wall.a : wall.b];
  if (!fixedNode || !movingNode) return;
  drag = {
    kind: "wall-endpoint",
    wallId,
    endpoint,
    structure: wall.structure,
    thickness: wall.thickness,
    fixedPoint: { x: fixedNode.x, y: fixedNode.y },
    currentPoint: { x: movingNode.x, y: movingNode.y },
    moved: false,
  };
  isDragging.value = true;
  (event.currentTarget as Element).setPointerCapture?.(event.pointerId);
}

function onCanvasPointerDown(event: PointerEvent) {
  if (event.button === 1 || (event.button === 0 && (spacePressed.value || panMode.value))) {
    event.preventDefault();
    viewport.startPan(event, canvasSvg.value);
    (event.currentTarget as Element).setPointerCapture?.(event.pointerId);
    return;
  }
  if (editMode.value === "wall") {
    if (!drawingWall.value || event.button !== 0) return;
    event.preventDefault();
    const raw = worldPoint(event);
    if (!raw) return;
    const snapped = draft.value.snapWallPoint(raw, drawStartPoint.value ?? undefined);
    if (!drawStartPoint.value) {
      drawStartPoint.value = snapped.point;
      wallCursorSnap.value = snapped;
      errorMessage.value = "";
      return;
    }
    const createdWallId = draft.value.addWall(drawStartPoint.value, snapped.point, {
      thickness: newWallThickness.value,
      structure: newWallStructure.value,
    });
    if (!createdWallId) {
      errorMessage.value = "墙体长度不能小于 100 mm。";
      return;
    }
    errorMessage.value = "";
    drawStartPoint.value = null;
    wallCursorSnap.value = null;
    selectedWallId.value = createdWallId;
    markChanged();
    return;
  }
  if (!placingEntry.value) return;
  if (event.button !== 0) return;
  event.preventDefault();
  const point = worldPoint(event);
  if (point) placeFurniture(point);
}

function placeFurniture(point: { x: number; y: number }, elevation?: number) {
  if (!placingEntry.value) return;
  const createdId = draft.value.add(placingEntry.value.semanticCategory, point, {
    width: placingEntry.value.defaultWidth,
    depth: placingEntry.value.defaultDepth,
    height: placingEntry.value.defaultHeight,
    presetId: placingEntry.value.presetId,
    elevation,
  });
  if (!createdId) {
    errorMessage.value = !placingOnWall.value && draft.value.roomAt(point) ? NO_ROOM_MESSAGE : "请点击房间内部区域放置家具。";
    return;
  }
  errorMessage.value = "";
  cancelPlacing();
  selectedId.value = createdId;
  activeTab.value = "selected";
  markChanged();
}

function onBackdropPointerDown(event: PointerEvent) {
  if (placingEntry.value || drawingWall.value || drag) return;
  if (event.button !== 0 || spacePressed.value || panMode.value) return;
  if (editMode.value === "wall") {
    const point = worldPoint(event);
    const hitWall = point ? draft.value.wallAt(point) : null;
    if (hitWall) {
      selectedWallId.value = hitWall;
      highlightedRoomId.value = null;
      return;
    }
    selectedWallId.value = null;
    highlightedRoomId.value = point ? draft.value.roomAt(point) : null;
    viewport.beginPan(event, canvasSvg.value, { thresholdPx: 4 });
    return;
  }
  const point = worldPoint(event);
  highlightedRoomId.value = point ? draft.value.roomAt(point) : null;
  viewport.beginPan(event, canvasSvg.value, { thresholdPx: 4 });
}

function onBackdropDoubleClick(event: MouseEvent) {
  if (placingEntry.value || drawingWall.value || drag || panMode.value) return;
  const point = worldPoint(event);
  if (!point) return;
  const roomId = draft.value.roomAt(point);
  if (roomId) openRoomEditor(roomId);
}

function onFurniturePointerDown(event: PointerEvent, id: string) {
  if (editMode.value !== "furniture" || placingEntry.value || spacePressed.value || panMode.value) return;
  event.stopPropagation();
  event.preventDefault();
  startMove(event, id);
}

function startMove(event: PointerEvent, id: string) {
  const item = draft.value.document.furniture[id];
  const point = worldPoint(event);
  if (!item || !point) return;
  highlightedRoomId.value = null;
  selectedId.value = id;
  activeTab.value = "selected";
  draft.value.beginChange();
  drag = { kind: "move", id, dx: point.x - item.x, dy: point.y - item.y };
  isDragging.value = true;
  (event.currentTarget as Element).setPointerCapture?.(event.pointerId);
}

/** 缩放时不动的点：靠墙一侧的中点或墙角；拖的正是墙角那个手柄时退回家具中心。 */
function fixedPoint(
  item: { x: number; y: number; width: number; depth: number; rotation: number },
  fixed: { x: number; y: number },
  handle: ScaleHandleKey,
) {
  const grabbed = { x: handle.includes("e") ? 1 : -1, y: handle.includes("s") ? 1 : -1 };
  if (fixed.x === grabbed.x && fixed.y === grabbed.y) return { x: item.x, y: item.y };
  const angle = (item.rotation * Math.PI) / 180;
  const dx = (fixed.x * item.width) / 2;
  const dy = (fixed.y * item.depth) / 2;
  return {
    x: item.x + dx * Math.cos(angle) - dy * Math.sin(angle),
    y: item.y + dx * Math.sin(angle) + dy * Math.cos(angle),
  };
}

function startScale(event: PointerEvent, id: string, handle: ScaleHandleKey = "se") {
  const item = draft.value.document.furniture[id];
  const point = worldPoint(event);
  if (!item || !point) return;
  highlightedRoomId.value = null;
  selectedId.value = id;
  activeTab.value = "selected";
  const fixed = draft.value.fixedSides(id);
  const scaleOrigin = fixedPoint(item, fixed, handle);
  const startDist = Math.hypot(point.x - scaleOrigin.x, point.y - scaleOrigin.y);
  if (startDist < 1) return;
  // 与画布手柄使用同一拉伸方式
  const freeMode = canvas.value?.furniture.find((entry) => entry.id === id)?.resizeMode === "free";
  draft.value.beginChange();
  drag = {
    kind: "scale",
    id,
    handle,
    freeMode,
    startWidth: item.width,
    startDepth: item.depth,
    startDist,
    startPoint: point,
    startCenter: { x: item.x, y: item.y },
    scaleOrigin,
    fixed,
  };
  isDragging.value = true;
  (event.currentTarget as Element).setPointerCapture?.(event.pointerId);
}

function startRotate(event: PointerEvent, id: string) {
  const item = draft.value.document.furniture[id];
  const point = worldPoint(event);
  if (!item || !point) return;
  highlightedRoomId.value = null;
  selectedId.value = id;
  activeTab.value = "selected";
  draft.value.beginChange();
  drag = {
    kind: "rotate",
    id,
    startRotation: item.rotation,
    startCenter: { x: item.x, y: item.y },
    startPoint: point,
  };
  isDragging.value = true;
  isRotating.value = true;
  rotatingBadge.value = { x: item.x, y: item.y, angle: normalizeAngle(item.rotation) };
  (event.currentTarget as Element).setPointerCapture?.(event.pointerId);
}

function setFurnitureRotation(id: string, angle: number): boolean {
  const current = draft.value;
  const item = current.document.furniture[id];
  if (!item) return true;
  const next = normalizeAngle(angle);
  const delta = next - item.rotation;
  if (delta === 0) return true;
  const fits = current.rotate(id, delta);
  if (fits) markChanged();
  else revision.value += 1;
  return fits;
}

function onRotationInput(value: number | undefined) {
  if (!selectedId.value || value === undefined || !Number.isFinite(value)) return;
  const fits = setFurnitureRotation(selectedId.value, value);
  errorMessage.value = fits ? "" : NO_ROOM_MESSAGE;
}

function onCanvasPointerMove(event: PointerEvent) {
  if (viewport.hasPanSession()) {
    viewport.movePan(event);
    return;
  }
  if (editMode.value === "wall" && drawingWall.value) {
    const raw = worldPoint(event);
    wallCursorSnap.value = raw ? draft.value.snapWallPoint(raw, drawStartPoint.value ?? undefined) : null;
    return;
  }
  if (placingEntry.value) {
    ghostPoint.value = worldPoint(event);
    return;
  }
  if (!drag) return;
  const point = worldPoint(event);
  if (!point) return;
  if (drag.kind === "wall-move") {
    const step = event.altKey ? 10 : 50;
    const rawOffset =
      (point.x - drag.startPoint.x) * drag.nx + (point.y - drag.startPoint.y) * drag.ny;
    const snappedOffset = Math.round(rawOffset / step) * step;
    drag.offsetMm = snappedOffset;
    if (Math.abs(snappedOffset) >= step) drag.moved = true;
    if (drag.moved) {
      const dx = drag.nx * snappedOffset;
      const dy = drag.ny * snappedOffset;
      wallDragPreview.value = {
        ax: drag.ax + dx,
        ay: drag.ay + dy,
        bx: drag.bx + dx,
        by: drag.by + dy,
        thickness: drag.thickness || 120,
        virtual: drag.structure === "virtual",
        label: `${snappedOffset >= 0 ? "+" : ""}${snappedOffset} mm`,
      };
    } else {
      wallDragPreview.value = null;
    }
    return;
  }
  if (drag.kind === "wall-endpoint") {
    const snapped = draft.value.snapWallPoint(point, drag.fixedPoint);
    drag.currentPoint = snapped.point;
    drag.moved = true;
    const len = Math.round(
      Math.hypot(snapped.point.x - drag.fixedPoint.x, snapped.point.y - drag.fixedPoint.y),
    );
    wallDragPreview.value = {
      ax: drag.fixedPoint.x,
      ay: drag.fixedPoint.y,
      bx: snapped.point.x,
      by: snapped.point.y,
      thickness: drag.thickness || 120,
      virtual: drag.structure === "virtual",
      label: `${len} mm`,
    };
    return;
  }
  if (drag.kind === "move") {
    draft.value.move(drag.id, point.x - drag.dx, point.y - drag.dy);
    markChanged();
  } else if (drag.kind === "scale") {
    const item = draft.value.document.furniture[drag.id];
    if (!item) return;
    if (drag.freeMode) {
      const rad = (item.rotation * Math.PI) / 180;
      const cos = Math.cos(rad);
      const sin = Math.sin(rad);
      const dx = point.x - drag.startPoint.x;
      const dy = point.y - drag.startPoint.y;
      const localDx = dx * cos + dy * sin;
      const localDy = -dx * sin + dy * cos;
      if (isWallMounted(item)) {
        const edge = drag.handle === "e" ? 1 : -1;
        draft.value.dragWallEdge(drag.id, edge, drag.startWidth + edge * localDx, {
          ...drag.startCenter,
          width: drag.startWidth,
        });
        markChanged();
        return;
      }
      // 一侧不动时，另一侧的位移就是尺寸变化；否则两侧各变一半。
      const growX = drag.fixed.x ? 1 : 2;
      const growY = drag.fixed.y ? 1 : 2;
      let nextW = drag.startWidth;
      let nextD = drag.startDepth;
      if (drag.handle.includes("e")) nextW = drag.startWidth + growX * localDx;
      if (drag.handle.includes("w")) nextW = drag.startWidth - growX * localDx;
      if (drag.handle.includes("s")) nextD = drag.startDepth + growY * localDy;
      if (drag.handle.includes("n")) nextD = drag.startDepth - growY * localDy;
      draft.value.scaleTo(drag.id, nextW, nextD, "free");
    } else {
      const { scaleOrigin, startPoint, startDist } = drag;
      const dx = point.x - scaleOrigin.x;
      const dy = point.y - scaleOrigin.y;
      // 靠墙时只算沿手柄方向的位移，否则沿墙往里收也会因离墙变远而放大。
      const dist = drag.fixed.x || drag.fixed.y
        ? Math.max(1, (dx * (startPoint.x - scaleOrigin.x) + dy * (startPoint.y - scaleOrigin.y)) / startDist)
        : Math.hypot(dx, dy);
      const factor = dist / startDist;
      draft.value.scaleTo(drag.id, drag.startWidth * factor, drag.startDepth * factor, "proportional");
    }
    markChanged();
  } else {
    const item = draft.value.document.furniture[drag.id];
    if (!item) return;
    const nextAngle = computeDragRotation({
      startRotation: drag.startRotation,
      center: drag.startCenter,
      startPoint: drag.startPoint,
      currentPoint: point,
      shiftKey: event.shiftKey,
      altKey: event.altKey,
    });
    setFurnitureRotation(drag.id, nextAngle);
    const { x, y, rotation } = draft.value.document.furniture[drag.id];
    rotatingBadge.value = { x, y, angle: normalizeAngle(rotation) };
  }
}

async function commitWallDrag(activeDrag: WallMoveDrag | WallEndpointDrag) {
  const current = draft.value;
  if (activeDrag.structure === "load_bearing") {
    try {
      await ElMessageBox.confirm(
        "该墙体标记为承重墙，确认移动其位置吗？",
        "确认移动承重墙",
        {
          confirmButtonText: "确认移动",
          cancelButtonText: "取消",
          type: "warning",
        },
      );
    } catch {
      return;
    }
  }
  const nextId =
    activeDrag.kind === "wall-move"
      ? current.moveWall(activeDrag.wallId, activeDrag.offsetMm)
      : current.moveWallEndpoint(activeDrag.wallId, activeDrag.endpoint, activeDrag.currentPoint);
  if (!nextId) {
    errorMessage.value = "无法移动到该位置：会压扁相邻空间或与现有门窗冲突。";
    return;
  }
  errorMessage.value = "";
  selectedWallId.value = nextId;
  markChanged();
}

/** 结束进行中的拖动并记为一步；墙体拖动只是预览，由 endDrag 决定是否应用。 */
function finishDrag() {
  if (viewport.hasPanSession()) {
    viewport.endPan();
  }
  const finished = drag;
  drag = null;
  isDragging.value = false;
  isRotating.value = false;
  rotatingBadge.value = null;
  wallDragPreview.value = null;
  if (finished) {
    draft.value.endChange();
    // 此时才写入历史，刷新撤销按钮。
    revision.value += 1;
  }
  return finished;
}

function endDrag() {
  const finished = finishDrag();
  if (
    finished
    && (finished.kind === "wall-move" || finished.kind === "wall-endpoint")
    && finished.moved
    && (finished.kind === "wall-endpoint" || Math.abs(finished.offsetMm) >= 10)
  ) {
    void commitWallDrag(finished);
  }
}

function applyPresetSize(option: { width: number; depth: number; height: number }) {
  if (!selectedId.value) return;
  applyEdit(draft.value.setSize(selectedId.value, option.width, option.depth, option.height));
}

function onFreeWidthInput(value: number | undefined) {
  if (!selectedId.value || !selected.value || value === undefined || !Number.isFinite(value)) return;
  applyEdit(draft.value.scaleTo(selectedId.value, value, selected.value.depth, "free"));
}

function onFreeDepthInput(value: number | undefined) {
  if (!selectedId.value || !selected.value || value === undefined || !Number.isFinite(value)) return;
  applyEdit(draft.value.scaleTo(selectedId.value, selected.value.width, value, "free"));
}

function onWallItemSizeInput(width: number | undefined, height: number | undefined) {
  const item = selected.value;
  if (!selectedId.value || !item) return;
  draft.value.setSize(selectedId.value, width ?? item.width, item.depth, height ?? item.height);
  markChanged();
}

function onElevationInput(value: number | undefined) {
  if (!selectedId.value || value === undefined || !Number.isFinite(value)) return;
  draft.value.setElevation(selectedId.value, value);
  markChanged();
}

function resetElevation() {
  if (!selectedId.value) return;
  draft.value.setElevation(selectedId.value);
  markChanged();
}

function scaleSelected(factor: number) {
  if (!selectedId.value || !selected.value) return;
  applyEdit(draft.value.scaleTo(
    selectedId.value,
    selected.value.width * factor,
    selected.value.depth * factor,
  ));
}

function rotateSelected() {
  if (!selectedId.value) return;
  applyEdit(draft.value.rotate(selectedId.value, 90));
}

function duplicateSelected() {
  if (!selectedId.value) return;
  const createdId = draft.value.duplicate(selectedId.value);
  if (!createdId) {
    const item = draft.value.document.furniture[selectedId.value];
    errorMessage.value = item && draft.value.roomAt(item) ? NO_ROOM_MESSAGE : "家具在房间外，无法复制。";
    return;
  }
  errorMessage.value = "";
  selectedId.value = createdId;
  markChanged();
}

function removeSelected() {
  if (!selectedId.value) return;
  draft.value.remove(selectedId.value);
  if (!draft.value.document.furniture[selectedId.value]) {
    selectedId.value = null;
    activeTab.value = "add";
  }
  markChanged();
}

onMounted(() => {
  phoneQuery?.addEventListener("change", syncPhone);
  window.addEventListener("keydown", onWindowKeyDown);
  window.addEventListener("keyup", onWindowKeyUp);
});

onBeforeUnmount(() => {
  if (drag || numberInputActive.value) draft.value.endChange();
  window.removeEventListener("mouseup", releaseNumberButton);
  canvasObserver?.disconnect();
  phoneQuery?.removeEventListener("change", syncPhone);
  window.removeEventListener("keydown", onWindowKeyDown);
  window.removeEventListener("keyup", onWindowKeyUp);
});
</script>

<style scoped>
.plan-editor-root {
  position: relative;
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  height: 100%;
  overflow: hidden;
}

.editor-alerts {
  position: absolute;
  top: 52px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 6;
  display: flex;
  flex-direction: column;
  gap: 6px;
  width: min(560px, calc(100% - 32px));
  pointer-events: auto;
}

.plan-editor {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  height: 100%;
  background: var(--color-bg-base);
  overflow: hidden;
}

.editor-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 44px;
  padding: 6px 14px;
  border-bottom: 1px solid var(--color-border);
  background: var(--color-bg-base);
  flex-shrink: 0;
}

.editor-title {
  margin: 0;
  color: var(--color-text-heading);
  font-size: var(--font-size-title);
  font-weight: var(--font-weight-heading);
  line-height: 1.3;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.editor-title-input {
  width: 240px;
  min-width: 80px;
  padding: 3px 8px;
  border: 1px solid transparent;
  border-radius: var(--radius-control);
  background: none;
  font-family: inherit;
}

.editor-title-input:hover {
  border-color: var(--color-border);
}

.editor-title-input:focus {
  border-color: var(--color-primary);
  outline: none;
}

.toolbar-heading {
  min-width: 0;
}

.title-row {
  display: flex;
  align-items: center;
  flex-wrap: nowrap;
  gap: 8px;
  min-width: 0;
}

.status-badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: var(--radius-tag);
  border: 1px solid var(--color-border);
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
  flex-shrink: 0;
}

.status-badge-danger {
  border-color: var(--color-danger);
  background: #fef2f2;
  color: var(--color-danger);
}

.plan-stage {
  display: flex;
  flex: 1;
  min-height: 0;
  width: 100%;
  overflow: hidden;
}

.canvas-shell {
  position: relative;
  flex: 1;
  min-width: 0;
  height: 100%;
  overflow: hidden;
  background: #e8e8e6;
}

.placing-banner {
  position: absolute;
  top: 12px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 4;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 6px 12px;
  border-radius: 999px;
  border: 1px solid var(--color-primary);
  background: var(--color-bg-base);
  box-shadow: 0 2px 8px rgba(17, 24, 39, 0.08);
  font-size: var(--font-size-caption);
  white-space: nowrap;
}

.placing-banner-title {
  color: var(--color-text-heading);
  font-weight: 600;
}

.placing-banner-hint {
  color: var(--color-text-secondary);
}

.placing-banner-cancel {
  border: 0;
  padding: 0;
  background: transparent;
  color: var(--color-primary);
  font-size: var(--font-size-caption);
  font-weight: 500;
  cursor: pointer;
}

.placing-banner-cancel:hover {
  text-decoration: underline;
}

.plan-canvas {
  display: block;
  width: 100%;
  height: 100%;
  touch-action: none;
  cursor: default;
}

.plan-canvas.placing {
  cursor: crosshair;
}

.plan-canvas.panning {
  cursor: grab;
}

.plan-canvas.grabbing {
  cursor: grabbing;
}

.zoom-pan-btn {
  border-right: 1px solid var(--color-border);
}

.zoom-pan-btn.active {
  background: var(--color-primary-light);
  color: var(--color-primary);
}

.zoom-controls {
  position: absolute;
  right: 12px;
  bottom: 12px;
  z-index: 4;
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-tag);
  background: rgba(255, 255, 255, 0.94);
  box-shadow: 0 2px 8px rgba(17, 24, 39, 0.08);
  overflow: hidden;
}

.zoom-btn {
  border: 0;
  min-width: 30px;
  height: 28px;
  padding: 0 8px;
  background: transparent;
  color: var(--color-text-primary);
  font-size: var(--font-size-caption);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  cursor: pointer;
}

.zoom-btn:hover:not(:disabled) {
  background: var(--color-bg-subtle);
  color: var(--color-primary);
}

.zoom-btn:disabled {
  color: var(--color-text-muted);
  cursor: not-allowed;
}

.zoom-percent {
  min-width: 52px;
  border-left: 1px solid var(--color-border);
  border-right: 1px solid var(--color-border);
}

.canvas-backdrop {
  fill: transparent;
  cursor: inherit;
  pointer-events: all;
}

.grid-line {
  stroke: #d4d4d1;
  stroke-width: 10;
  pointer-events: none;
}

.room-floor {
  stroke: none;
  pointer-events: none;
}

.room-highlight {
  fill: color-mix(in srgb, var(--color-primary) 14%, transparent);
  stroke: var(--color-primary);
  stroke-width: 56;
  stroke-dasharray: 120 80;
  pointer-events: none;
}

.wall-fill {
  stroke: none;
  pointer-events: none;
}

.wall-fill.low-wall {
  stroke: #8c887f;
  stroke-width: 18;
  stroke-dasharray: 90 60;
}

.wall-fill.editable {
  pointer-events: all;
  cursor: move;
}

.wall-fill.editable:hover {
  stroke: var(--color-primary);
  stroke-width: 40;
}

.wall-fill.virtual {
  fill: none;
  stroke: #7c847d;
  stroke-width: 48;
  stroke-dasharray: 120 90;
}

.wall-fill.selected {
  stroke: var(--color-primary);
  stroke-width: 72;
}

.wall-endpoint {
  fill: var(--color-bg-base);
  stroke: var(--color-primary);
  stroke-width: 36;
  pointer-events: all;
  cursor: grab;
}

.wall-draw-preview {
  stroke: var(--color-primary);
  stroke-opacity: 0.65;
  stroke-linecap: butt;
  pointer-events: none;
}

.wall-draw-preview.virtual {
  stroke-dasharray: 120 90;
}

.wall-draw-length {
  fill: var(--color-primary);
  font-size: 160px;
  font-weight: 600;
  paint-order: stroke;
  stroke: rgba(255, 255, 255, 0.92);
  stroke-width: 42px;
  pointer-events: none;
}

.wall-snap-dot {
  fill: var(--color-bg-base);
  stroke: var(--color-primary);
  stroke-width: 30;
  pointer-events: none;
}

.wall-snap-dot.snapped,
.wall-snap-dot.active {
  fill: var(--color-primary);
}

.plan-furniture.dimmed {
  opacity: 0.4;
  pointer-events: none;
}

.toolbar-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
  flex-shrink: 0;
}

.mode-switch {
  display: inline-flex;
  padding: 2px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-tag);
  background: var(--color-bg-subtle);
}

.mode-pill {
  border: 0;
  padding: 4px 10px;
  border-radius: calc(var(--radius-tag) - 1px);
  background: transparent;
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  font-weight: 500;
  cursor: pointer;
}

.mode-pill.active {
  background: var(--color-bg-base);
  color: var(--color-primary);
  box-shadow: 0 1px 2px rgba(17, 24, 39, 0.08);
}

.wall-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.wall-tool-section,
.wall-selected-section,
.wall-prop-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.wall-selected-section {
  padding-top: 12px;
  border-top: 1px solid var(--color-border);
}

.opening-clear {
  fill: #f6f1e8;
  stroke: none;
  pointer-events: none;
}

.opening-line {
  stroke: #6d736d;
  stroke-width: 26;
  stroke-linecap: square;
  pointer-events: none;
}

.door-arc,
.door-leaf {
  stroke: #8a9089;
  stroke-width: 32;
  stroke-linecap: round;
  stroke-linejoin: round;
  pointer-events: none;
}

.dim-line {
  stroke: #a08b74;
  stroke-width: 14;
  stroke-linecap: square;
  pointer-events: none;
}

.dim-text {
  fill: #8f7a64;
  font-size: 118px;
  font-variant-numeric: tabular-nums;
  pointer-events: none;
}

.room-label {
  pointer-events: auto;
  cursor: pointer;
}

.room-label.placing {
  pointer-events: none;
  cursor: crosshair;
}

.room-label:not(.placing):hover .room-name,
.room-label.highlighted .room-name {
  fill: var(--color-primary);
}

.room-name {
  fill: #222826;
  font-size: 230px;
  font-weight: 600;
  paint-order: stroke;
  stroke: rgba(255, 252, 248, 0.96);
  stroke-width: 52px;
}

.room-area {
  fill: #555c57;
  font-size: 168px;
  paint-order: stroke;
  stroke: rgba(255, 252, 248, 0.9);
  stroke-width: 36px;
}

.plan-furniture {
  cursor: grab;
}

.plan-furniture.placing {
  cursor: crosshair;
}

.plan-furniture-touch {
  fill: transparent;
  stroke: none;
}

.plan-furniture-hit {
  fill: transparent;
  stroke: none;
}

.plan-furniture-hit.selected {
  fill: rgba(246, 226, 184, 0.45);
  stroke: #8a5a12;
  stroke-width: 40;
}

.plan-furniture-hit.outside {
  fill: rgba(239, 68, 68, 0.16);
  stroke: #ef4444;
  stroke-width: 42;
  stroke-dasharray: 90 60;
}

.plan-furniture-symbol {
  stroke-linecap: round;
  stroke-linejoin: round;
  pointer-events: none;
}

.scale-handles {
  pointer-events: auto;
}

.scale-handle {
  fill: #fff;
  stroke: #8a5a12;
  stroke-width: 24;
  cursor: nwse-resize;
  pointer-events: all;
}

.scale-handle.outside {
  stroke: #ef4444;
}

.rotate-stem {
  stroke: #8a5a12;
  stroke-width: 24;
  stroke-dasharray: 48 36;
  pointer-events: none;
}

.rotate-stem.outside {
  stroke: #ef4444;
}

.rotate-handle {
  cursor: grab;
  pointer-events: all;
}

.rotate-handle-bg {
  fill: #fff;
  stroke: #8a5a12;
  stroke-width: 24;
  transition: fill 0.12s ease, stroke 0.12s ease;
}

.rotate-handle-icon {
  fill: none;
  stroke: #8a5a12;
  stroke-width: 2.5;
  stroke-linecap: round;
  stroke-linejoin: round;
  pointer-events: none;
  transition: stroke 0.12s ease;
}

.rotate-handle:hover .rotate-handle-bg {
  fill: #fef3c7;
}

.rotate-handle.dragging {
  cursor: grabbing;
}

.rotate-handle.dragging .rotate-handle-bg {
  fill: #8a5a12;
}

.rotate-handle.dragging .rotate-handle-icon {
  stroke: #fff;
}

.rotate-handle.outside .rotate-handle-bg {
  stroke: #ef4444;
}

.rotate-handle.outside .rotate-handle-icon {
  stroke: #ef4444;
}

.rotate-handle.outside:hover .rotate-handle-bg {
  fill: #fef2f2;
}

.rotate-handle.outside.dragging .rotate-handle-bg {
  fill: #ef4444;
}

.rotate-handle.outside.dragging .rotate-handle-icon {
  stroke: #fff;
}

.rotate-badge {
  pointer-events: none;
}

.rotate-badge-bg {
  fill: #1f2937;
  fill-opacity: 0.9;
}

.rotate-badge-text {
  fill: #ffffff;
  font-size: 148px;
  font-weight: 600;
}

.outside-badge {
  pointer-events: none;
}

.outside-badge-bg {
  fill: #ef4444;
}

.outside-badge-text {
  fill: #ffffff;
  font-size: 158px;
  font-weight: 600;
}

.placement-ghost {
  opacity: 0.72;
  pointer-events: none;
}

.placement-ghost-box {
  stroke-width: 42;
  stroke-dasharray: 90 60;
}

.placement-ghost-box.valid {
  fill: color-mix(in srgb, var(--color-primary) 14%, transparent);
  stroke: var(--color-primary);
}

.placement-ghost-box.invalid {
  fill: rgba(239, 68, 68, 0.16);
  stroke: #ef4444;
}

.plan-catalog,
.plan-actions {
  display: flex;
  flex-direction: column;
  width: 280px;
  flex-shrink: 0;
  height: 100%;
  background: var(--color-bg-base);
  overflow: hidden;
}

.plan-catalog {
  width: 264px;
  border-right: 1px solid var(--color-border);
}

.plan-actions {
  border-left: 1px solid var(--color-border);
  transition: width 0.16s ease;
}

.plan-actions-wide {
  width: 380px;
}

.side-panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-shrink: 0;
  padding: 10px 12px;
  border-bottom: 1px solid var(--color-border);
}

.side-panel-title {
  color: var(--color-text-heading);
  font-size: var(--font-size-body);
  font-weight: 600;
}

.side-panel-link {
  border: 0;
  padding: 0;
  background: transparent;
  color: var(--color-primary);
  font-size: var(--font-size-caption);
  cursor: pointer;
}

.selected-header-actions {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.panel-close-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--color-text-secondary);
  font-size: 16px;
  line-height: 1;
  cursor: pointer;
}

.panel-close-btn:hover {
  background: var(--color-bg-subtle);
  color: var(--color-text-heading);
}

.panel-tabs {
  display: grid;
  grid-template-columns: 1fr 1fr;
  border-bottom: 1px solid var(--color-border);
  flex-shrink: 0;
}

.panel-tab {
  border: 0;
  border-bottom: 2px solid transparent;
  padding: 10px 8px;
  background: transparent;
  color: var(--color-text-secondary);
  font-size: var(--font-size-body);
  font-weight: 500;
  cursor: pointer;
  transition: color 0.15s ease, border-color 0.15s ease;
}

.panel-tab:hover {
  color: var(--color-text-heading);
}

.panel-tab.active {
  color: var(--color-primary);
  border-bottom-color: var(--color-primary);
}

.panel-body {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  padding: 12px;
}

.catalog-panel {
  gap: 10px;
}

.group-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.group-pill {
  padding: 3px 8px;
  border-radius: var(--radius-tag);
  border: 1px solid var(--color-border);
  background: var(--color-bg-base);
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  cursor: pointer;
  transition: all 0.12s ease;
}

.group-pill:hover {
  color: var(--color-text-heading);
  border-color: var(--color-border-strong);
}

.group-pill.active {
  border-color: var(--color-primary);
  background: var(--color-primary);
  color: #ffffff;
}

.catalog-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  align-content: start;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding-right: 2px;
}

.catalog-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 8px 6px;
  border-radius: var(--radius-button);
  border: 1px solid var(--color-border);
  background: var(--color-bg-page);
  color: var(--color-text-primary);
  cursor: pointer;
  transition: border-color 0.12s ease, background-color 0.12s ease;
}

.catalog-card:hover {
  border-color: var(--color-primary);
  background: var(--color-bg-base);
}

.catalog-card.active {
  border-color: var(--color-primary);
  background: var(--color-primary-light);
}

.catalog-card-icon {
  width: 42px;
  height: 36px;
  flex-shrink: 0;
}

.wall-material-swatch {
  width: 100%;
  height: 36px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
}

.wall-material-swatch.is-grille {
  background-image: repeating-linear-gradient(
    90deg,
    rgba(28, 18, 10, 0.34) 0 2px,
    rgba(255, 255, 255, 0.14) 2px 3px,
    transparent 3px 7px
  );
}

.wall-scope-switch {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 4px;
  padding: 3px;
  margin-top: 8px;
  background: var(--color-surface-subtle, #f4f3ef);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
}

.wall-scope-btn {
  padding: 5px 8px;
  border: none;
  border-radius: calc(var(--radius-button) - 2px);
  background: transparent;
  color: var(--color-text-muted);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: background-color 0.15s ease, color 0.15s ease;
}

.wall-scope-btn.active {
  background: var(--color-surface, #ffffff);
  color: var(--color-text-heading);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
}

.catalog-card-name {
  color: var(--color-text-heading);
  font-size: var(--font-size-caption);
  font-weight: 500;
  line-height: 1.25;
}

.catalog-card-size {
  color: var(--color-text-muted);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  line-height: 1.2;
}

.catalog-empty {
  grid-column: 1 / -1;
  margin: 24px 0;
  text-align: center;
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
}

.selected-panel {
  gap: 12px;
  overflow-y: auto;
}

.selected-panel-replace {
  overflow: hidden;
}

.selected-sub-tabs {
  margin: -4px -12px 0;
}

.adjust-tab-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
  flex: 1;
  min-height: 0;
}

.replace-tab-body {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
}

.action-header {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--color-border);
}

.selected-title-row,
.selected-meta-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.selected-name {
  margin: 0;
  color: var(--color-text-heading);
  font-size: var(--font-size-title);
  font-weight: 600;
}

.selected-size {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
}

.mini-tag {
  display: inline-flex;
  align-items: center;
  padding: 2px 6px;
  border-radius: var(--radius-tag);
  border: 1px solid var(--color-border);
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  font-size: 11px;
  white-space: nowrap;
}

.mini-tag-primary {
  border-color: color-mix(in srgb, var(--color-primary) 30%, #fff);
  background: var(--color-primary-light);
  color: var(--color-primary);
}

.mini-tag-danger {
  border-color: var(--color-danger);
  background: #fef2f2;
  color: var(--color-danger);
}

.size-presets {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.section-label {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  font-weight: 500;
}

.size-chip-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.size-chip {
  padding: 4px 8px;
  border-radius: var(--radius-tag);
  border: 1px solid var(--color-border);
  background: var(--color-bg-base);
  color: var(--color-text-primary);
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
  cursor: pointer;
}

.size-chip:hover {
  border-color: var(--color-primary);
}

.size-chip.active {
  border-color: var(--color-primary);
  background: var(--color-primary);
  color: #ffffff;
}

.rotation-control {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.rotation-input-wrap {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.rotation-input-wrap :deep(.el-input-number) {
  width: 96px;
}

.rotation-unit {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
}

.action-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.action-grid :deep(.el-button),
/* 两个类名才能稳定盖过组件库给相邻按钮加的左边距。 */
.el-button.full-width-btn {
  display: flex;
  width: 100%;
  margin-left: 0;
  margin-right: 0;
  justify-content: center;
}

.selected-footer {
  margin-top: auto;
  padding-top: 12px;
  border-top: 1px solid var(--color-border);
}

.selected-empty {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  text-align: center;
}

.selected-label {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
  line-height: 1.5;
}

.scale-handle.edge-handle {
  fill: var(--color-primary);
  stroke: var(--color-bg-base);
}

.free-size-controls {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.free-size-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.free-size-row :deep(.el-input-number) {
  width: 148px;
}

.replace-section {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
  flex: 1;
}

.replace-section-full {
  height: 100%;
}

.replace-grid-full {
  grid-template-columns: repeat(auto-fill, minmax(104px, 1fr));
  gap: 10px;
}

.replace-card {
  gap: 6px;
  padding: 10px 8px;
}

.replace-card-icon {
  width: 56px;
  height: 46px;
  flex-shrink: 0;
}

.replace-card-thumb {
  width: 72px;
  height: 54px;
  object-fit: contain;
  border-radius: 5px;
}

.replace-card-3d-placeholder {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 72px;
  height: 54px;
  border-radius: 5px;
  background: var(--color-bg-muted);
  color: var(--color-text-secondary);
  font-size: 11px;
  font-weight: 500;
}

.replace-section-inline {
  flex: 0 0 auto;
  padding: 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-control);
  background: var(--color-bg-subtle);
}

.replace-header-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.replace-scope-switch {
  display: inline-flex;
  padding: 2px;
  border-radius: var(--radius-control);
  background: var(--color-bg-muted);
}

.scope-pill {
  padding: 2px 8px;
  border: 0;
  border-radius: calc(var(--radius-control) - 2px);
  background: transparent;
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  cursor: pointer;
}

.scope-pill.active {
  background: var(--color-bg-base);
  color: var(--color-text-primary);
  font-weight: 500;
}

.replace-grid {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}

.replace-grid-inline {
  max-height: 210px;
}

.replace-section-3d {
  flex: 0 0 auto;
  padding: 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-control);
  background: var(--color-bg-subtle);
}

.replace-grid-3d {
  max-height: 240px;
}

.catalog-card-thumb {
  width: 56px;
  height: 44px;
  object-fit: contain;
  border-radius: 4px;
}

.catalog-card-3d-placeholder {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 56px;
  height: 44px;
  border-radius: 4px;
  background: var(--color-bg-muted);
  color: var(--color-text-secondary);
  font-size: 10px;
  font-weight: 500;
}

.mode-pill:disabled,
.panel-tab:disabled {
  opacity: 0.45;
  cursor: not-allowed;
  pointer-events: auto;
}

.is-disabled-block {
  opacity: 0.5;
}

.size-chip:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.catalog-card {
  position: relative;
}

.card-3d-badge {
  position: absolute;
  top: 6px;
  right: 6px;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--color-primary-subtle);
  color: var(--color-primary);
  font-size: 10px;
  font-weight: 600;
  line-height: 1.4;
}

@media (max-width: 900px) {
  .plan-stage {
    flex-direction: column;
  }

  .canvas-shell {
    order: 0;
    min-height: 460px;
  }

  .drawer-head {
    order: 1;
  }

  .mobile-panel-tabs {
    order: 2;
  }

  .plan-catalog,
  .plan-actions {
    order: 3;
    width: 100%;
    height: auto;
    max-height: 360px;
    border-left: 0;
    border-right: 0;
    border-top: 1px solid var(--color-border);
  }
}

.drawer-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-shrink: 0;
  padding: 6px 12px;
  border-top: 1px solid var(--color-border);
  background: var(--color-bg-base);
}

@media (max-width: 767px) {
  .editor-toolbar {
    padding: 6px 10px;
  }

  .toolbar-actions {
    flex: 1;
    justify-content: flex-end;
    gap: 6px;
  }

  .toolbar-actions > .mode-switch {
    margin-right: auto;
  }

  .canvas-shell {
    min-height: 0;
  }

  .plan-catalog,
  .plan-actions {
    height: 38dvh;
    max-height: none;
  }

  .panel-body {
    padding-bottom: calc(12px + env(safe-area-inset-bottom));
    overflow-y: auto;
  }

  .catalog-grid {
    grid-template-columns: repeat(4, minmax(0, 1fr));
    overflow: visible;
  }

  .group-pills {
    flex-wrap: nowrap;
    flex-shrink: 0;
    overflow-x: auto;
    scrollbar-width: none;
  }

  .group-pill {
    flex-shrink: 0;
  }
}

@media (pointer: coarse) {
  .mode-pill,
  .group-pill,
  .scope-pill,
  .size-chip,
  .zoom-btn,
  .panel-tab,
  .placing-banner-cancel {
    min-height: 36px;
  }

  .plan-actions :deep(.el-button),
  .toolbar-actions :deep(.el-button) {
    min-height: 34px;
  }

  /* 小于 16px 时 iOS 会在聚焦时放大整个页面。 */
  .plan-editor-root :deep(input) {
    font-size: 16px;
  }
}
</style>
