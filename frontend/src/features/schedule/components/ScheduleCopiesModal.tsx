// src/features/schedule/components/ScheduleCopiesModal.tsx
import { useState } from 'react';
import type { FormEvent } from 'react';
import { Copy, Loader2, RotateCcw, Trash2, X } from 'lucide-react';

import Button from '@/components/ui/Button';
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/Dialog';
import FormField from '@/components/ui/FormField';
import IconButton from '@/components/ui/IconButton';
import InlineAlert from '@/components/ui/InlineAlert';
import { Input, Select } from '@/components/ui/Input';
import { useConfirm } from '@/context/confirmContext';
import { MAX_SCHEDULE_COPIES, useScheduleCopies } from '@/features/schedule/hooks/useScheduleCopies';
import { notify } from '@/lib/notify';
import type { Assignment, ScheduleCopy, ScheduleCopyBoard } from '@/types';

export interface ScheduleCopiesModalProps {
    locationId: number;
    // The week's Sunday, "YYYY-MM-DD"
    weekStart: string;
    // The board on screen, unsaved edits included: what a copy stores
    assignments: Assignment[];
    // The board has unsaved edits
    isDirty: boolean;
    onLoad: (copy: ScheduleCopy, board: ScheduleCopyBoard) => void;
    onBackToSaved: () => void;
    onClose: () => void;
}

const NAME_MAX_LENGTH = 40;

const formatSavedAt = (iso: string) =>
    new Date(iso).toLocaleString('he-IL', { day: 'numeric', month: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit' });

/**
 * The week's saved copies: save the board as a named copy, load one back onto the board, or go back to
 * the saved schedule. None of it changes the real schedule. Mount it only while open.
 */
export default function ScheduleCopiesModal({
    locationId, weekStart, assignments, isDirty, onLoad, onBackToSaved, onClose,
}: ScheduleCopiesModalProps) {
    const copies = useScheduleCopies(locationId, weekStart);
    const confirm = useConfirm();

    const handleLoad = async (copy: ScheduleCopy) => {
        if (isDirty && !(await confirm({
            title: 'לטעון את העותק במקום הלוח הנוכחי?',
            description: 'בלוח יש שינויים שלא נשמרו, והם יימחקו. הסידור השמור לא ישתנה.',
            confirmText: 'טעינה ללוח',
        }))) return;
        const board = await copies.load(copy.id);
        if (board) onLoad(copy, board);
    };

    const handleDelete = async (copy: ScheduleCopy) => {
        if (await confirm({
            title: `למחוק את העותק "${copy.name}"?`,
            description: 'אי אפשר לשחזר עותק שנמחק. הסידור השמור לא ישתנה.',
            confirmText: 'מחיקה',
            tone: 'danger',
        })) await copies.remove(copy.id);
    };

    const handleBackToSaved = async () => {
        if (await confirm({
            title: 'לחזור לסידור השמור?',
            description: 'השינויים שבלוח ולא נשמרו יימחקו.',
            confirmText: 'חזרה לסידור',
        })) onBackToSaved();
    };

    return (
        <Dialog open onOpenChange={(open) => { if (!open && !copies.isBusy) onClose(); }}>
            <DialogContent size="lg" closeOnBackdrop={false} className="p-0 rounded-2xl flex flex-col">
                <div className="flex justify-between items-start p-5 border-b border-slate-100">
                    <div className="space-y-1">
                        <DialogTitle className="text-slate-800 flex items-center gap-2">
                            <Copy className="text-blue-600" size={22} />
                            עותקים של הסידור
                        </DialogTitle>
                        <DialogDescription>
                            אפשר לשמור עד {MAX_SCHEDULE_COPIES} עותקים לכל שבוע, בנפרד מהסידור עצמו. העובדים לא רואים אותם.
                        </DialogDescription>
                    </div>
                    <DialogClose
                        aria-label="סגירה"
                        disabled={copies.isBusy}
                        className="text-slate-400 hover:text-slate-600 transition disabled:opacity-50"
                    >
                        <X size={20} />
                    </DialogClose>
                </div>

                <div className="p-6 space-y-6">
                    {copies.failure && (
                        <InlineAlert variant="error" title={copies.failure.title}>{copies.failure.error.message}</InlineAlert>
                    )}

                    {copies.isLoading ? (
                        <div className="py-6 flex justify-center text-slate-500" role="status" aria-label="טוען עותקים">
                            <Loader2 className="animate-spin" size={24} />
                        </div>
                    ) : copies.loadError ? (
                        <InlineAlert
                            variant="error"
                            title="טעינת העותקים נכשלה"
                            action={{ label: 'נסה שוב', onClick: copies.reload }}
                        >
                            {copies.loadError.message}
                        </InlineAlert>
                    ) : (
                        <>
                            <SaveCopyForm copies={copies} assignments={assignments} onSaved={onClose} />
                            <section aria-label="עותקים שמורים" className="space-y-2">
                                <h3 className="text-sm font-semibold text-slate-700">עותקים שמורים</h3>
                                {copies.copies.length === 0 ? (
                                    <p className="text-sm text-slate-500">עדיין אין עותקים לשבוע הזה.</p>
                                ) : (
                                    <ul className="space-y-2">
                                        {copies.copies.map(copy => (
                                            <CopyRow
                                                key={copy.id}
                                                copy={copy}
                                                isLoading={copies.loadingId === copy.id}
                                                disabled={copies.isBusy}
                                                onLoad={() => void handleLoad(copy)}
                                                onDelete={() => void handleDelete(copy)}
                                            />
                                        ))}
                                    </ul>
                                )}
                            </section>
                        </>
                    )}

                    {isDirty && (
                        <div className="flex flex-wrap items-center justify-between gap-3 pt-4 border-t border-slate-100">
                            <p className="text-sm text-slate-600">בלוח יש שינויים שלא נשמרו.</p>
                            <Button variant="outline" onClick={() => void handleBackToSaved()} disabled={copies.isBusy}>
                                <RotateCcw size={16} />
                                חזרה לסידור השמור
                            </Button>
                        </div>
                    )}
                </div>
            </DialogContent>
        </Dialog>
    );
}

interface SaveCopyFormProps {
    copies: ReturnType<typeof useScheduleCopies>;
    assignments: Assignment[];
    onSaved: () => void;
}

/** Saves the board under a name; once every place is used, in place of a copy the user picks. */
function SaveCopyForm({ copies, assignments, onSaved }: SaveCopyFormProps) {
    const confirm = useConfirm();
    const [name, setName] = useState('');
    const [replaceId, setReplaceId] = useState<number | null>(null);
    // Found in the current list, so a copy someone deleted meanwhile is no longer picked
    const replaced = copies.isFull ? copies.copies.find(copy => copy.id === replaceId) : undefined;
    const isEmptyBoard = assignments.length === 0;
    const canSave = !isEmptyBoard && name.trim() !== '' && (!copies.isFull || !!replaced);

    const handleSubmit = async (event: FormEvent) => {
        event.preventDefault();
        if (replaced && !(await confirm({
            title: `להחליף את העותק "${replaced.name}"?`,
            description: 'העותק הקודם יימחק, ואי אפשר לשחזר אותו.',
            confirmText: 'החלפה',
            tone: 'danger',
        }))) return;
        const saved = await copies.save({ name: name.trim(), assignments, replaceId: replaced?.id ?? null });
        if (!saved) return;
        notify.success('העותק נשמר', `"${name.trim()}". הסידור השמור לא השתנה.`);
        onSaved();
    };

    return (
        <form onSubmit={(event) => void handleSubmit(event)} className="space-y-3">
            <FormField
                label="שם העותק"
                htmlFor="copy-name"
                hint={isEmptyBoard ? 'הלוח ריק, אין מה לשמור.' : 'נשמר הלוח כפי שהוא מוצג, כולל שינויים שלא נשמרו.'}
            >
                <Input
                    id="copy-name"
                    value={name}
                    onChange={(event) => setName(event.target.value)}
                    maxLength={NAME_MAX_LENGTH}
                    placeholder="למשל: לפני השינויים"
                    autoComplete="off"
                    disabled={isEmptyBoard}
                />
            </FormField>
            {copies.isFull && (
                <FormField label="העותק שיוחלף" htmlFor="copy-replace" hint="כל המקומות תפוסים, לכן העותק החדש יחליף עותק קיים.">
                    <Select
                        id="copy-replace"
                        value={replaced?.id ?? ''}
                        onChange={(event) => setReplaceId(Number(event.target.value) || null)}
                        disabled={isEmptyBoard}
                    >
                        <option value="">בחר עותק</option>
                        {copies.copies.map(copy => (
                            <option key={copy.id} value={copy.id}>{copy.name} · {formatSavedAt(copy.created_at)}</option>
                        ))}
                    </Select>
                </FormField>
            )}
            <Button type="submit" loading={copies.isSaving} disabled={!canSave || copies.isBusy}>
                שמירת עותק של הלוח
            </Button>
        </form>
    );
}

interface CopyRowProps {
    copy: ScheduleCopy;
    isLoading: boolean;
    disabled: boolean;
    onLoad: () => void;
    onDelete: () => void;
}

function CopyRow({ copy, isLoading, disabled, onLoad, onDelete }: CopyRowProps) {
    return (
        <li className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 p-3">
            <div className="min-w-0">
                <p className="font-medium text-slate-800 truncate" title={copy.name}>{copy.name}</p>
                <p className="text-xs text-slate-500">
                    {formatSavedAt(copy.created_at)}{copy.created_by_name && ` · ${copy.created_by_name}`}
                </p>
            </div>
            <div className="flex items-center gap-2 shrink-0">
                <Button variant="soft" size="sm" onClick={onLoad} loading={isLoading} disabled={disabled} aria-label={`טעינה ללוח: ${copy.name}`}>
                    טעינה ללוח
                </Button>
                <IconButton label={`מחיקת העותק ${copy.name}`} tone="subtleDanger" onClick={onDelete} disabled={disabled}>
                    <Trash2 size={16} />
                </IconButton>
            </div>
        </li>
    );
}
