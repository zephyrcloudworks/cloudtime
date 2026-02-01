# Copyright (c) 2025, Daniyal Ahmad and contributors
# For license information, please see license.txt

import frappe
import requests
from xml.etree import ElementTree as ET
from frappe.model.document import Document
from frappe.utils import get_datetime, getdate

import json


class AttendanceSync(Document):
	@frappe.whitelist()
	def sync_attendance(self, from_date, to_date, employee_code=None):
		"""
		Fetches the attendance logs from the external SOAP API and processes them to create Attendance records.
		"""

		# calculated_attendance_data = self.fetch_calculate_attendance(from_date, to_date)

		attendance_data = fetch_attendance_logs(employee_code, from_date, to_date)
		# Process the fetched attendance data
		if attendance_data:
			self.process_attendance_data(attendance_data)
		else:
			frappe.msgprint("No attendance data fetched from the external system.")

	@frappe.whitelist(allow_guest=True)
	def fetch_calculate_attendance(self, from_date, to_date):
		"""
		Fetch attendance data using the CalculateAttendance SOAP API method.
		"""
		# Fetch client ID and secret from the Attendance Device Configuration doctype
		device_config = frappe.get_single("Attendance Device Configuration")

		client_id = device_config.client_id
		client_secret = device_config.client_secret
		url = device_config.url
		# Check if client_id and client_secret are present
		if not client_id or not client_secret or not url:
			frappe.throw(
				"Kindly configure the 'Attendance Device Configuration' Doctype with client_id and client_secret and url."
			)

		# SOAP API endpoint

		# Constructing the SOAP payload for CalculateAttendance
		payload = f"""
        <soap:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">
            <soap:Body>
                <CalculateAttendance xmlns="http://tempuri.org/">
                    <FromDate>{from_date}</FromDate>
                    <ToDate>{to_date}</ToDate>
                    <clientId>{client_id}</clientId>
                    <clientSeceret>{client_secret}</clientSeceret>
                </CalculateAttendance>
            </soap:Body>
        </soap:Envelope>
        """

		headers = {"Content-Type": "text/xml"}

		# Make the request to the SOAP API
		try:
			response = requests.post(url, headers=headers, data=payload)
			# Check for a valid response
			if response.status_code == 200:
				# Parse the SOAP XML response
				return response.text
			else:
				frappe.throw(f"Failed to fetch attendance data: {response.status_code} - {response.text}")

		except Exception as e:
			frappe.throw(f"Error occurred while fetching attendance data: {str(e)}")

	@staticmethod
	def process_attendance_data(attendance_data):
		"""
		Processes the attendance data and creates Attendance records.
		"""
		attendance_records = attendance_data.get("data", [])

		for record in attendance_records:
			# Extract Employee Code from the record
			employee_code = record.get("EmployeeCode")

			# Check if the employee exists in the Employee doctype using attendance_device_id
			employee = frappe.db.get_value(
				"Employee", {"attendance_device_id": employee_code}, ["name", "employee_name"]
			)

			if not employee:
				# If no employee found, just skip to the next record
				frappe.msgprint(f"Employee with device ID {employee_code} not found.")
				continue

			employee_id, employee_name = employee

			# Extract relevant data from the attendance record
			attendance_status = record.get("AttStatus")
			frappe.msgprint(str(f"{record.get('AttStatus')} for {record.get('EmployeeCode')}"))
			overtime_duration = record.get("OverTime", 0)
			attendance_date = getdate(record.get("AttendanceDate"))  # Convert to a date object
			shift_name_from_data = record.get("ShiftName")
			total_working_minutes = record.get("TotalDuration")
			applicable_attendance = ["Present", "Absent", "On Leave", "Half Day", "Work From Home"]  # noqa
			if attendance_status not in applicable_attendance:
				attendance_status = "Absent"

			# Convert InTime and OutTime to datetime objects
			in_time = get_datetime(record.get("InTimeDateTime"))
			out_time = (
				get_datetime(record.get("OutTimeDateTime"))
				if record.get("OutTimeDateTime") != "1900-01-01T00:00:00"
				else None
			)
			# Print for debugging (you can remove this later)
			total_working_hours = 0
			if total_working_minutes > 0:
				total_working_hours = total_working_minutes / 60
			weekly_off_status = None
			d = frappe.get_single("Overtime Rate")
			configured_weekly_off_status = d.weekly_off_status
			if configured_weekly_off_status == shift_name_from_data:
				weekly_off_status = configured_weekly_off_status
			elif shift_name_from_data != configured_weekly_off_status:
				x = check_if_public_holiday(attendance_date, employee_id)
				if x == "Public Holiday":
					weekly_off_status = "Public Holiday"
				elif attendance_status == "Present":
					weekly_off_status = "Normal Day"

			# Prepare attendance document data
			attendance_doc = frappe.new_doc("Attendance")
			attendance_doc.employee = employee_id
			attendance_doc.employee_name = employee_name
			attendance_doc.attendance_date = attendance_date
			attendance_doc.status = attendance_status
			attendance_doc.custom_overt_time_status = weekly_off_status
			attendance_doc.custom_cloud_time_shift = (
				shift_name_from_data if shift_name_from_data else "Not Available"
			)
			attendance_doc.custom_over_time = overtime_duration
			attendance_doc.in_time = in_time
			attendance_doc.out_time = out_time
			attendance_doc.custom_total_working_minutes = total_working_minutes
			attendance_doc.custom_total_working_hours = total_working_hours
			attendance_doc.custom_remarks = "Auto-created via Attendance Sync"

			# Save and submit the Attendance document
			try:
				existing_attendance = frappe.db.exists(
					"Attendance", {"employee": employee_id, "attendance_date": attendance_date}
				)
				if existing_attendance:
					frappe.msgprint(
						f"Attendance already exists for <b>{employee_name}</b> on <b>{attendance_date}</b>."
					)
					continue

				attendance_doc.insert()
				attendance_doc.submit()
				attendance_doc = frappe.get_doc("Attendance", attendance_doc.name)
				attendance_doc.add_comment("Comment", "Auto-created via Attendance Sync")

				frappe.msgprint(
					f"Attendance record created for <b>{employee_name}</b> on <b>{attendance_date}</b>"
				)

			except Exception as e:
				frappe.msgprint(
					f"Failed to create attendance record for {employee_name} on {attendance_date}: {str(e)}"
				)
				frappe.log_error(
					title="Attendance Sync Error", message=f"{employee_name} - {attendance_date}: {str(e)}"
				)


@frappe.whitelist(allow_guest=True)
def fetch_attendance_logs(employee_code=None, from_date=None, to_date=None):
	"""
	Fetch attendance logs from an external SOAP API and return as JSON.
	"""
	# Fetch client ID and secret from the Attendance Device Configuration doctype
	device_config = frappe.get_single("Attendance Device Configuration")

	client_id = device_config.client_id
	client_secret = device_config.client_secret
	url = device_config.url
	# Check if client_id and client_secret are present
	if not client_id or not client_secret or not url:
		frappe.throw(
			"Kindly configure the 'Attendance Device Configuration' Doctype with client_id and client_secret and url."
		)

	# SOAP API endpoint

	# Constructing the SOAP payload
	payload = f"""
    <soap:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">
        <soap:Body>
            <AttendanceLogs xmlns="http://tempuri.org/">
                <EmployeeCode>{employee_code or ""}</EmployeeCode>
                <FromDate>{from_date}</FromDate>
                <ToDate>{to_date}</ToDate>
                <clientId>{client_id}</clientId>
                <clientSeceret>{client_secret}</clientSeceret>
            </AttendanceLogs>
        </soap:Body>
    </soap:Envelope>
    """

	headers = {"Content-Type": "text/xml"}

	# Make the request to the SOAP API
	try:
		response = requests.post(url, headers=headers, data=payload)

		# Check for a valid response
		if response.status_code == 200:
			# Parse the SOAP XML response
			return parse_soap_response(response.text)
		else:
			frappe.throw(f"Failed to fetch attendance logs: {response.status_code} - {response.text}")

	except Exception as e:
		frappe.throw(f"Error occurred while fetching attendance logs: {str(e)}")


def parse_soap_response(response_text):
	"""
	Parse the SOAP XML response and extract the JSON content from <AttendanceLogsResult>.
	"""
	try:
		# Parse the XML response
		root = ET.fromstring(response_text)

		# Define the namespace if it exists (you may need to adjust the URI)
		namespaces = {"soap": "http://schemas.xmlsoap.org/soap/envelope/", "ns": "http://tempuri.org/"}

		# Find the <AttendanceLogsResult> tag in the XML using namespaces
		result = root.find(".//ns:AttendanceLogsResult", namespaces)

		if result is not None and result.text:
			# Extract the JSON string from the <AttendanceLogsResult> tag
			json_data = result.text.strip()

			# Print or log the raw JSON string for debugging

			# Since it's a JSON string within a string, we need to load it as JSON
			try:
				# First load the string itself (it may be escaped, so load twice)
				parsed_data = json.loads(json_data)

				# If "data" inside the JSON string is itself a string, load it again
				if isinstance(parsed_data.get("data"), str):
					parsed_data["data"] = json.loads(parsed_data["data"])

				return parsed_data
			except json.JSONDecodeError as e:
				frappe.throw(f"Failed to parse JSON from response: {str(e)}")
		else:
			frappe.throw("Invalid or empty response from the SOAP API.")

	except ET.ParseError as e:
		frappe.throw(f"Failed to parse SOAP response: {str(e)}")


def check_if_public_holiday(date, employee):
	date = getdate(date)  # Convert the date to a proper date object

	# Step 1: Check if the employee has an assigned Holiday List
	holiday_list = frappe.db.get_value("Employee", {"name": employee}, "holiday_list")

	# Step 2: If the employee does not have an assigned Holiday List, check the Company's default Holiday List
	if not holiday_list:
		company = frappe.db.get_value("Employee", {"name": employee}, "company")  # Get the employee's company
		holiday_list = frappe.db.get_value("Company", {"name": company}, "default_holiday_list")

	# Step 3: If there is a Holiday List (from Employee or Company), check for a public holiday in that list
	if holiday_list:
		is_holiday = frappe.db.exists(
			"Holiday",
			{
				"holiday_date": date,
				"parent": holiday_list,  # Ensure the holiday is part of the assigned holiday list
			},
		)
		if is_holiday:
			return "Public Holiday"
	else:
		over_all_is_holiday = frappe.db.exists("Holiday", {"holiday_date": date})
		if over_all_is_holiday:
			return "Public Holiday"

	return None
