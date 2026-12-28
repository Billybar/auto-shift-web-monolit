// src/components/mishmarot/MishmarotDepartmentPicker.tsx
import Button from '@/components/ui/Button';
import FormField from '@/components/ui/FormField';
import InlineAlert from '@/components/ui/InlineAlert';
import { Select } from '@/components/ui/Input';
import type { MishmarotDepartments } from '@/hooks/useMishmarotDepartments';

export interface MishmarotDepartmentPickerProps {
    mishmarot: MishmarotDepartments;
    disabled: boolean;
    // Shown when there is no list to pick from: what happens with the connected department
    withoutListHint: string;
}

/** The location's department in Mishmarot. Nothing to pick when the departments can't be listed. */
export default function MishmarotDepartmentPicker({ mishmarot, disabled, withoutListHint }: MishmarotDepartmentPickerProps) {
    const { departments, isLoadingDepartments: isLoading } = mishmarot;

    return (
        <>
            {mishmarot.departmentsError && !isLoading && (
                <InlineAlert
                    variant="warning"
                    title="טעינת המחלקות מ-Mishmarot נכשלה"
                    action={{ label: 'נסה שוב', onClick: mishmarot.reloadDepartments }}
                >
                    {mishmarot.departmentsError}
                    {departments.length === 0 && ` ${withoutListHint}`}
                </InlineAlert>
            )}
            {(departments.length > 0 || isLoading) && (
                <FormField
                    label="מחלקה ב-Mishmarot"
                    htmlFor="mishmarot-department"
                    hint="הבחירה נשמרת לאתר הזה בדפדפן הזה."
                >
                    <Select
                        id="mishmarot-department"
                        value={mishmarot.departmentId}
                        onChange={(e) => mishmarot.chooseDepartment(e.target.value)}
                        disabled={disabled}
                        className="rounded-lg p-2.5"
                    >
                        <option value="" disabled>{isLoading ? 'טוען מחלקות...' : 'בחר מחלקה'}</option>
                        {departments.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
                    </Select>
                    <Button variant="link" size="sm" onClick={mishmarot.reloadDepartments} disabled={disabled}>
                        רענן את רשימת המחלקות
                    </Button>
                </FormField>
            )}
        </>
    );
}
