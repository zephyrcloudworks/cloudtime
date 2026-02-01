// Copyright (c) 2025, Daniyal Ahmad and contributors
// For license information, please see license.txt

frappe.ui.form.on("Attendance Sync", {
    sync(frm) {
        let args = {
            from_date: frm.doc.from_date,
            to_date: frm.doc.to_date
        };

        // Check if the form is set to fetch for a single employee
        if (frm.doc.fetch_for_single_employee && frm.doc.employee) {
            args.employee_code = frm.doc.employee_device_id; // Ensure this is correct
        }

        // Call the sync_attendance method
        frm.call("sync_attendance", args)
            .then(r => {
                if (r.message) {
                    frappe.msgprint("Successfully synced attendance data.");
                }
            })
            .catch(error => {
                console.error("Error syncing attendance:", error);
                frappe.msgprint("Failed to sync attendance data. Please check console for details.");
            });
    },

    refresh(frm) {
        frm.add_custom_button(__("Calculate Attendance"), function () {
            let args = {
                from_date: frm.doc.from_date,
                to_date: frm.doc.to_date
            };

            // Call the calculate_attendance method
            frm.call("fetch_calculate_attendance", args)
                .then(r => {
                    if (r.message) {
                        console.log(r.message);
                        frappe.msgprint("Successfully calculated attendance.");
                    }
                })
                .catch(error => {
                    console.error("Error calculating attendance:", error);
                    frappe.msgprint("Failed to calculate attendance. Please check console for details.");
                });
        });
    }
});
