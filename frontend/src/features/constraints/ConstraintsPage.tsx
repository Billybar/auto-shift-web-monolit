import { useState } from 'react';
import { UploadCloud } from 'lucide-react';
import Button from '@/components/ui/Button';
import { useAuth } from '@/context/useAuth';
import { canManage } from '@/components/layout/navItems';
import WeeklyConstraintsBoard from './WeeklyConstraintsBoard';
import ImportConstraintsModal from './components/ImportConstraintsModal';
import { useAppLocation } from '@/context/useAppLocation';
import { useDemo } from '@/features/demo/hooks/useDemo';

export default function ConstraintsPage() {
    // --- Modal State ---
    const [isImportModalOpen, setIsImportModalOpen] = useState<boolean>(false);

    // --- Auth State ---
    const { user } = useAuth();
    // --- Get Location
    const { selectedLocationId } = useAppLocation();
    
    // Admins, managers and schedulers import constraints and mark "must work"
    const isManager = canManage(user);
    // The public demo has no constraints import (its routes answer 404 there)
    const { isEnabled: isDemo } = useDemo();
    const canImport = isManager && !isDemo;

    // Check if a valid location is selected (must be a number, not an empty string)
    const hasValidLocation = typeof selectedLocationId === 'number';

    return (
        <div className="w-full max-w-6xl mx-auto pt-2 pb-6 flex flex-col gap-4">
            
            {/* Manager actions bar: only for those who manage the location */}
            {canImport && (
                <div className="flex justify-end px-1">
                    <Button
                        onClick={() => setIsImportModalOpen(true)}
                        // Disable the button if no valid location is selected
                        disabled={!hasValidLocation}
                        title={!hasValidLocation ? 'יש לבחור מיקום תחילה' : 'ייבוא אילוצים'}
                        className="shadow-sm"
                    >
                        <UploadCloud size={18} />
                        ייבוא אילוצים ממערכת חיצונית
                    </Button>
                </div>
            )}

            {/* Main Constraints Board */}
            {/* Natural height: the page (main) scrolls when needed. No overflow-hidden here, so the board's sticky save bar can pin to main */}
            <div className="shadow-md rounded-2xl border border-slate-200 p-4 lg:p-5 bg-white">
                <WeeklyConstraintsBoard 
                    // Pass the real ID from the JWT token, fallback to 0 safely
                    employeeId={user?.employee_id || 0} 
                    employeeName={user?`${user.first_name} ${user.last_name}` : 'Unknown Employee'}
                    isManager={isManager}
                />
            </div>

            {/* The Import Modal Component (reports its own result to the user) */}
            {/* Mounted only while open, so each opening starts with an empty form */}
            {canImport && isImportModalOpen && hasValidLocation && (
                <ImportConstraintsModal
                    onClose={() => setIsImportModalOpen(false)}
                    locationId={selectedLocationId}
                />
            )}
        </div>
    );
}