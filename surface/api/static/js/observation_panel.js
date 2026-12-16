// Each adapter identifies a reading by its source row and variable ID.
// The displayed row number can change while sorting or filtering.
function observationPanel(adapter) {
    return {
        data() {
            return { panelExpanded:true, bulkDialog:false, readingSelection:null, readingVersion:0 };
        },
        computed: {
            panelWritable() { return adapter.write; },
            panelVisible() { return adapter.visible(this); },
            selectedReading() {
                const pick = this.readingSelection;
                if (!pick || !this.panelVisible) return null;
                return this.readingDetail(pick.row, pick.id, this.readingVersion);
            },
            readingCaption() {
                const item = this.selectedReading;
                return item ? [item.label, item.title, item.value || '—'].join(' · ')
                    : 'Select a cell to view its observer and remarks.';
            },
            remarkEditable() {
                const item = this.selectedReading;
                return !!(item && this.panelWritable && item.filled && !item.locked && !adapter.busy(this));
            },
            copyTargets() {
                const source = this.selectedReading;
                if (!this.remarkEditable || !source.note.trim()) return [];
                return adapter.ids(this).filter(id => String(id) !== String(source.id))
                    .map(id => this.readingDetail(source.row,id))
                    .filter(item => item && item.filled && !item.locked && item.note !== source.note);
            },
            replaceCount() { return this.copyTargets.filter(item => item.note.trim()).length; }
        },
        methods: {
            resetReading() {
                this.readingSelection = null;
                this.bulkDialog = false;
            },
            pickReading(e) {
                if (e.rowIndex == null || !e.column) return; // panel or popup has focus
                const id = adapter.id(e.column.getColDef());
                if (e.rowPinned || id == null) return this.resetReading();
                const row = e.api.getDisplayedRowAtIndex(e.rowIndex)?.data;
                this.readingSelection = row ? {row,id} : null;
            },
            readingDetail(row, id) {
                if (!row || id == null) return null;
                const detail = adapter.describe(this,row,id);
                if (!detail) return null;
                const value = String(detail.value ?? '').trim();
                const filled = !!value && !(detail.numeric && Number(value) === -99.9) && !/^\/+$/u.test(value);
                // Drop an empty username or name separator without changing the saved observer.
                const observer = String(detail.observer ?? '').trim()
                    .replace(/^(?:[-–—](?:\s+|$))+|(?:\s+[-–—])+$/g, '').trim();
                return {...detail, observer, row, id, value, filled, note:detail.note || ''};
            },
            readingTooltip(row,id,notice) {
                const item = this.readingDetail(row,id);
                return [notice, item?.note && 'Remarks: '+item.note, item?.observer && 'Observer: '+item.observer]
                    .filter(Boolean).join('\n');
            },
            editRemark(value) {
                if (!this.remarkEditable) return;
                const {row,id} = this.selectedReading;
                adapter.change(this,row,id,value || '');
                this.readingVersion++;
                adapter.refresh(this,row);
            },
            copyRemark() {
                const source = this.selectedReading;
                if (this.remarkEditable && source.note.trim()) {
                    for (const target of this.copyTargets) {
                        adapter.change(this,target.row,target.id,source.note);
                    }
                    this.readingVersion++;
                    adapter.refresh(this,source.row);
                }
                this.bulkDialog = false;
            }
        }
    };
}
