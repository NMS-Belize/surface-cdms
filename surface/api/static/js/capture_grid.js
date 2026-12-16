// Shared by SYNOP, Monthly and Custom Forms. Load before creating the grid.
(function () {
    'use strict';

    // Own the input until AG Grid calls getValue. A menu closing or losing
    // focus must not erase the typed text or replace a selection with null.
    class CodeEditor {
        init(params) {
            this.params = params;
            this.codes = Array.from(new Set(params.values.map(v => String(v).trim()).filter(Boolean)));
            this.original = String(params.value ?? '');
            this.root = document.createElement('div');
            this.root.className = 'sc-code-picker ag-custom-component-popup';
            this.root.style.width = Math.max(155, params.column.getActualWidth()) + 'px';
            this.input = document.createElement('input');
            this.input.className = 'browser-default';
            this.input.setAttribute('aria-label', 'Filter codes for ' + params.colDef.headerName);
            this.input.setAttribute('role', 'combobox');
            this.input.setAttribute('aria-expanded', 'true');
            this.input.setAttribute('aria-controls', 'sc-code-options');
            this.input.autocomplete = 'off';
            const first = params.eventKey ?? params.charPress ?? '';
            this.startedTyping = first.length === 1;
            this.input.value = this.startedTyping ? first :
                ['Backspace', 'Delete'].includes(first) ? '' : this.original;
            this.list = document.createElement('div');
            this.list.id = 'sc-code-options';
            this.list.setAttribute('role', 'listbox');
            this.root.append(this.input, this.list);
            this.input.addEventListener('input', () => this.render(true));
            this.input.addEventListener('keydown', event => {
                if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                    event.preventDefault();
                    event.stopPropagation();
                    const n = this.options.length;
                    if (n) this.highlight(this.active < 0 ? (event.key === 'ArrowDown' ? 0 : n-1)
                        : (this.active + (event.key === 'ArrowDown' ? 1 : -1) + n) % n);
                } else if (event.key === 'Enter') {
                    event.preventDefault();
                    event.stopPropagation();
                    if (this.active >= 0) this.input.value = this.options[this.active];
                    if (!this.invalid()) this.params.stopEditing();
                } else if (event.key === 'Tab' || event.key === 'Escape') {
                    event.stopPropagation();
                    this.params.onKeyDown(event);
                } else {
                    event.stopPropagation();
                }
            });
            this.render(this.startedTyping);
        }

        render(filter) {
            const term = filter ? this.input.value.trim().toLowerCase() : '';
            this.options = this.codes.filter(c => c.toLowerCase().includes(term));
            this.list.textContent = '';
            this.active = -1;
            this.input.removeAttribute('aria-activedescendant');
            this.options.forEach((code, index) => {
                const option = document.createElement('div');
                option.id = 'sc-code-' + index;
                option.setAttribute('role', 'option');
                option.textContent = code;
                option.addEventListener('pointerdown', event => {
                    event.preventDefault();
                    event.stopPropagation();
                    this.input.value = code;
                    this.params.stopEditing();
                });
                this.list.appendChild(option);
            });
            if (!this.options.length) this.list.textContent = 'No matching code';
        }

        highlight(index) {
            this.active = index;
            Array.from(this.list.children).forEach((el, i) => el.setAttribute('aria-selected', String(i === index)));
            const selected = this.list.children[index];
            this.input.setAttribute('aria-activedescendant', selected.id);
            selected.scrollIntoView({block:'nearest'});
        }

        match() {
            const text = this.input.value.trim();
            if (!text || (this.params.allowMissing !== false && text === '/') || text === this.original) return text;
            return this.codes.find(c => c === text) ??
                this.codes.find(c => c.toLowerCase() === text.toLowerCase());
        }

        invalid() {
            if (this.match() !== undefined) return false;
            this.params.context.snackbar('Choose a listed code for ' + this.params.colDef.headerName, true);
            return true;
        }

        getGui() { return this.root; }
        isPopup() { return true; }
        isCancelAfterEnd() { return this.invalid(); }
        getValue() { return this.match() ?? this.params.value; }
        afterGuiAttached() {
            this.input.focus();
            if (!this.startedTyping) this.input.select();
        }
    }

    // Only measurement columns participate. Fixed labels, checkboxes and
    // calculation buttons have no variable field. Variable ID zero is valid.
    function horizontal(api, position, key, editing) {
        const columns = api.getAllDisplayedColumns().filter(column =>
            /^v?\d+$/.test(column.getColDef().field || ''));
        const count = columns.length;
        const total = count * api.getDisplayedRowCount();
        if (!total || position.rowPinned) return null;
        const step = key === 'ArrowRight' ? 1 : -1;
        const index = columns.indexOf(position.column);
        let cursor = position.rowIndex * count + (index < 0 && step < 0 ? 0 : index);
        for (let n = 0; n < total; n++) {
            cursor += step;
            // Arrow navigation cycles, but editing stops at the dataset boundary.
            if (editing && (cursor < 0 || cursor >= total)) return null;
            cursor = (cursor + total) % total;
            const rowIndex = Math.floor(cursor / count);
            const column = columns[cursor % count];
            if (!editing || column.isCellEditable(api.getDisplayedRowAtIndex(rowIndex))) {
                return {rowIndex, column};
            }
        }
        return null;
    }

    function navigateToNextCell(params) {
        const {api, key, previousCellPosition, nextCellPosition} = params;
        if (key !== 'ArrowRight' && key !== 'ArrowLeft') return nextCellPosition;
        return horizontal(api, previousCellPosition, key, false) || nextCellPosition;
    }

    // Capture arrows on the editor itself, including popups outside the row.
    // The listener belongs to the editor DOM and is released with it.
    function onCellEditingStarted({api, node, column}) {
        const editor = api.getCellEditorInstances({rowNodes:[node], columns:[column]})[0];
        const gui = editor?.getGui?.();
        if (!gui) return;
        gui.addEventListener('keydown', event => {
            if (event.isComposing || !['ArrowLeft','ArrowRight'].includes(event.key)) return;
            event.preventDefault();
            event.stopPropagation();
            const target = horizontal(api, {rowIndex:node.rowIndex, column}, event.key, true);
            if (!target || editor.invalid?.()) return;
            api.stopEditing();
            api.ensureIndexVisible(target.rowIndex);
            api.ensureColumnVisible(target.column);
            api.setFocusedCell(target.rowIndex, target.column);
            api.startEditingCell({rowIndex:target.rowIndex, colKey:target.column});
        }, true);
    }

    window.SurfaceCaptureGrid = {
        CodeEditor,
        navigation: {navigateToNextCell, onCellEditingStarted}
    };
})();
