// src/features/constraints/components/ImportConstraintsModal.tsx
import { useState } from 'react';
import type { ChangeEvent, FormEvent } from 'react';
import { X, UploadCloud } from 'lucide-react';
import InlineAlert from '@/components/ui/InlineAlert';
import Button from '@/components/ui/Button';
import FormField from '@/components/ui/FormField';
import { Input, Select } from '@/components/ui/Input';
import { Dialog, DialogClose, DialogContent, DialogTitle } from '@/components/ui/Dialog';
import {
    AUTO_SOURCE, IMPORT_SOURCES, type SourceChoice, useImportConstraints,
} from '@/features/constraints/hooks/useImportConstraints';
import { useMishmarotSync } from '@/features/constraints/hooks/useMishmarotSync';
import { useYalamSync } from '@/features/constraints/hooks/useYalamSync';
import ImportResultView from './ImportResultView';
import MishmarotSyncPanel from './MishmarotSyncPanel';
import YalamSyncPanel from './YalamSyncPanel';

export interface ImportConstraintsModalProps {
    onClose: () => void;
    locationId: number;
}

type ImportTab = 'sync' | 'mishmarot' | 'file';

const TABS: { tab: ImportTab; label: string }[] = [
    { tab: 'sync', label: 'סנכרון מ-Yalam' },
    { tab: 'mishmarot', label: 'סנכרון מ-Mishmarot' },
    { tab: 'file', label: 'העלאת קובץ' },
];

/**
 * Imports a week of constraints from an external system: synced straight from Yalam with the
 * scheduler's saved login (the default tab), read from Mishmarot by the browser extension, or from an
 * uploaded HTML export. Mount it only while open: each opening starts with an empty form.
 */
export default function ImportConstraintsModal({ onClose, locationId }: ImportConstraintsModalProps) {
    const [tab, setTab] = useState<ImportTab>('sync');
    const fileImport = useImportConstraints(locationId);
    // Yalam is contacted only while its tab is shown
    const yalamSync = useYalamSync(locationId, tab === 'sync');
    const mishmarotSync = useMishmarotSync(locationId, tab === 'mishmarot');
    const { file, source, setSource, weekStart, setWeekStart, chooseFile, submit, error } = fileImport;
    const isSubmitting = fileImport.isPending;
    const isBusy = isSubmitting || yalamSync.isConnecting || yalamSync.isSyncing || mishmarotSync.isSyncing;

    const result = { sync: yalamSync, mishmarot: mishmarotSync, file: fileImport }[tab].result;

    const handleFileChange = (e: ChangeEvent<HTMLInputElement>) => {
        const picked = e.target.files?.[0];
        if (picked) chooseFile(picked);
    };

    const handleSubmit = async (e: FormEvent) => {
        e.preventDefault();
        // A clean import closes the modal; anything the user should act on stays on screen
        if (await submit()) onClose();
    };

    return (
        // The backdrop doesn't close it (as before); Esc and X do, except while an import runs
        <Dialog open onOpenChange={(open) => { if (!open && !isBusy) onClose(); }}>
            <DialogContent
                size="md"
                closeOnBackdrop={false}
                aria-describedby={undefined}
                className="p-0 rounded-2xl flex flex-col"
            >
                {/* Header */}
                <div className="flex justify-between items-center p-5 border-b border-slate-100">
                    <DialogTitle className="text-slate-800 flex items-center gap-2">
                        <UploadCloud className="text-blue-600" size={24} />
                        ייבוא אילוצים ממערכת חיצונית
                    </DialogTitle>
                    <DialogClose
                        aria-label="סגירה"
                        disabled={isBusy}
                        className="text-slate-400 hover:text-slate-600 transition disabled:opacity-50"
                    >
                        <X size={20} />
                    </DialogClose>
                </div>

                {result ? (
                    /* Result: the import ran, but part of it couldn't be applied */
                    <ImportResultView result={result} origin={tab} onClose={onClose} />
                ) : (
                <>
                    {/* How to import: synced from Yalam or Mishmarot, or an uploaded file */}
                    <div className="px-6 pt-5">
                        <div role="tablist" className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-1">
                            {TABS.map(({ tab: option, label }) => (
                                <button
                                    key={option}
                                    id={`import-tab-${option}`}
                                    type="button"
                                    role="tab"
                                    aria-controls="import-tab-panel"
                                    aria-selected={tab === option}
                                    onClick={() => setTab(option)}
                                    disabled={isBusy}
                                    className={`px-3 py-1.5 text-sm rounded-md transition font-medium ${
                                        tab === option ? 'bg-white text-blue-700 shadow-sm' : 'text-slate-600 hover:text-slate-800'
                                    }`}
                                >
                                    {label}
                                </button>
                            ))}
                        </div>
                    </div>

                    <div role="tabpanel" id="import-tab-panel" aria-labelledby={`import-tab-${tab}`}>
                    {tab === 'sync' ? (
                        <YalamSyncPanel sync={yalamSync} onClose={onClose} />
                    ) : tab === 'mishmarot' ? (
                        <MishmarotSyncPanel sync={mishmarotSync} onClose={onClose} />
                    ) : (
                    <form onSubmit={handleSubmit} className="p-6 space-y-5">

                        {/* Error Banner */}
                        {error && <InlineAlert variant="error" title="הייבוא נכשל">{error}</InlineAlert>}

                        {/* Source Selection */}
                        <FormField label="מקור הנתונים" htmlFor="import-source">
                            <Select
                                id="import-source"
                                value={source}
                                onChange={(e) => setSource(e.target.value as SourceChoice)}
                                disabled={isSubmitting}
                                className="rounded-lg p-2.5"
                            >
                                <option value={AUTO_SOURCE}>זיהוי אוטומטי מהקובץ</option>
                                {IMPORT_SOURCES.map(src => (
                                    <option key={src.id} value={src.id}>{src.name}</option>
                                ))}
                            </Select>
                        </FormField>

                        {/* Start Date Selection */}
                        <FormField label="תאריך תחילת שבוע (ראשון)" htmlFor="import-week-start">
                            <Input
                                id="import-week-start"
                                type="date"
                                value={weekStart}
                                onChange={(e) => setWeekStart(e.target.value)}
                                disabled={isSubmitting}
                                className="rounded-lg p-2.5"
                            />
                        </FormField>

                        {/* File Upload */}
                        <FormField label="קובץ HTML" htmlFor="import-file">
                            <input
                                id="import-file"
                                type="file"
                                accept=".html,.htm"
                                onChange={handleFileChange}
                                disabled={isSubmitting}
                                className="w-full text-sm text-slate-500 file:mr-4 file:py-2.5 file:px-4 file:rounded-lg file:border-0 file:text-sm file:font-semibold file:bg-blue-50 file:text-blue-700 hover:file:bg-blue-100 transition disabled:opacity-60 cursor-pointer border border-slate-300 rounded-lg"
                            />
                            {file && (
                                <p className="mt-2 text-xs text-green-600 font-medium truncate">
                                    קובץ נבחר: {file.name}
                                </p>
                            )}
                        </FormField>

                        {/* Actions */}
                        <div className="flex justify-end gap-3 pt-4 border-t border-slate-100 mt-2">
                            <Button variant="secondary" onClick={onClose} disabled={isSubmitting} className="px-5 py-2.5">
                                ביטול
                            </Button>
                            <Button type="submit" loading={isSubmitting} disabled={!file} className="px-5 py-2.5 shadow-sm">
                                {isSubmitting ? 'מייבא נתונים...' : (
                                    <>
                                        <UploadCloud size={18} />
                                        ייבא עכשיו
                                    </>
                                )}
                            </Button>
                        </div>
                    </form>
                    )}
                    </div>
                </>
                )}
            </DialogContent>
        </Dialog>
    );
}
