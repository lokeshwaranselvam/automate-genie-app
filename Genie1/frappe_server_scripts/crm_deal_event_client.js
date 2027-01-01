// Create Event button and Events section (side panel) on CRM Deal.
// Follows the "Custom Event" client script on Opportunity: same fields,
// same categories per product, same subject format, same assignment.
// Map links stay in the Deal's Customer Location table (any field name). The
// Event stores only which row was picked (custom_deal_location); the mobile app
// reads the map through the linked Deal.

const EVENT_CATEGORIES = {
	"Rocotile": ["Site Visit", "Showroom Visit", "Video Call", "Installation", "Complaint Visit", "Collection", "Conference Call", "Client Visit"],
	"Bioman": ["Site Visit", "Showroom Visit", "Video Call", "Installation", "Maintenance", "Complaint Visit", "Collection", "Conference Call", "Client Visit"],
	"Bioman STP": ["Site Visit", "Showroom Visit", "Video Call", "Installation", "Maintenance", "Complaint Visit", "Collection", "Conference Call", "Client Visit"],
	"D'sign Doors": ["Showroom Visit", "Site Visit", "Video Call", "Measurement", "Installation", "Complaint Visit", "Collection", "Client Visit"],
	"Timbe": ["Showroom Visit", "Site Visit", "Video Call", "Measurement", "Installation", "Complaint Visit", "Collection", "Client Visit"],
	"Homegenie Villas": ["Client Visit", "Video Call", "Model Demo(Vellore)", "Model Demo(Sriperumbudur)", "Conference Call"],
}
const EVENT_LOCATION_TYPES = ["Site", "Home", "Others"]
const EVENT_PRODUCTS = Object.keys(EVENT_CATEGORIES)
const EVENT_SHORT_NAMES = {
	"D'sign Doors": "DD",
	"Rocotile": "Roco",
	"Bioman": "Bio",
	"Bioman STP": "Bio",
	"Timbe": "Timbe",
}

function eventCategoryField(product) {
	return "category_" + EVENT_PRODUCTS.indexOf(product)
}

function eventText(value) {
	return String(value ?? "").replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";")
}

function eventErrorText(error) {
	const text = (error && error.messages && error.messages[0]) || (error && error.message) || "Could not create the event"
	return String(text).replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim()
}

// Finds the table by its DocType, so its field name on the Deal does not matter.
function eventLocationRows(deal) {
	return Object.values(deal || {})
		.filter(Array.isArray)
		.flat()
		.filter((row) => row && row.doctype === "Customer Location")
}

// Saved map locations of one type. The number keeps two Sites apart.
function eventLocationChoices(rows, type) {
	return rows
		.filter((row) => String(row.location_type || "").trim().toLowerCase() === type.toLowerCase())
		.filter((row) => row.name && (row.location || (Number(row.latitude) && Number(row.longitude))))
		.map((row, i) => {
			const place = String(row.location || row.latitude + ", " + row.longitude).replace(/\s+/g, " ").trim()
			return { label: i + 1 + ". " + place.slice(0, 80), row }
		})
}

function eventTime(value) {
	const [h, m] = value.slice(11, 16).split(":").map(Number)
	return String(h % 12 || 12).padStart(2, "0") + ":" + String(m).padStart(2, "0") + (h < 12 ? " AM" : " PM")
}

function eventDay(value) {
	const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
	const [y, m, d] = value.slice(0, 10).split("-").map(Number)
	return d + " " + months[m - 1] + " " + y
}

function eventWhen(e) {
	const start = String(e.starts_on || "")
	const end = String(e.ends_on || "")
	if (!start) return ""
	let text = eventDay(start) + ", " + eventTime(start)
	if (end) text += " - " + (end.slice(0, 10) === start.slice(0, 10) ? "" : eventDay(end) + ", ") + eventTime(end)
	return text
}

function eventAssignees(e) {
	try {
		return JSON.parse(e._assign || "[]").join(", ")
	} catch (error) {
		return ""
	}
}

function eventGroup(title, events, emptyText) {
	const cards = events.map((e) => {
		const details = [e.event_category, e.status === "Open" ? "" : e.status].filter(Boolean).join(" - ")
		const assigned = eventAssignees(e)
		return (
			'<div style="padding:8px 10px;border-top:1px solid rgba(128,128,128,.25);overflow-wrap:anywhere">' +
			'<a class="text-ink-gray-9" style="font-weight:500" href="/app/event/' + encodeURIComponent(e.name) + '">' + eventText(e.subject || e.name) + "</a>" +
			'<div class="text-ink-gray-6" style="margin-top:4px">' + eventText(eventWhen(e)) + "</div>" +
			'<div class="text-ink-gray-6" style="margin-top:2px">' + eventText(details) + "</div>" +
			(assigned ? '<div class="text-ink-gray-6" style="margin-top:2px">Assigned: ' + eventText(assigned) + "</div>" : "") +
			"</div>"
		)
	})
	return (
		'<div style="border:1px solid rgba(128,128,128,.25);border-radius:8px;margin-bottom:10px;line-height:1.4">' +
		'<div class="text-ink-gray-8" style="padding:8px 10px;font-weight:600">' + title + " (" + events.length + ")</div>" +
		(cards.join("") || '<div class="text-ink-gray-5" style="padding:10px;border-top:1px solid rgba(128,128,128,.25);text-align:center">' + emptyText + "</div>") +
		"</div>"
	)
}

class CRMDeal {
	onLoad() {
		if (this.doc.__newDocument) return
		this.actions.push({
			label: __("Create Event"),
			icon: "calendar",
			onClick: () => this.openEventDialog(),
		})
	}

	onRender() {
		if (this.doc.__newDocument) return
		return this.loadDealEvents()
	}

	async openEventDialog() {
		const doc = this.doc
		const dealName = doc.name
		const choices = {}
		try {
			// Read saved rows from the server, so unsaved rows are never offered.
			const deal = await call("frappe.client.get", { doctype: "CRM Deal", name: dealName })
			const rows = eventLocationRows(deal)
			EVENT_LOCATION_TYPES.forEach((type) => (choices[type] = eventLocationChoices(rows, type)))
		} catch (error) {
			toast.error("Could not load the Deal locations: " + eventErrorText(error))
			return
		}
		const brand = String(doc.custom_brand || "").trim().toLowerCase()
		const product = EVENT_PRODUCTS.find((p) => p.toLowerCase() === brand) || ""

		// The category list depends on the product, so each product has its own
		// Category field and only the selected product's field is shown.
		const categoryFields = EVENT_PRODUCTS.map((p) => {
			const rule = "eval:doc.custom_product_enquired==" + JSON.stringify(p)
			return {
				fieldname: eventCategoryField(p),
				label: "Category",
				fieldtype: "Select",
				options: ["", ...EVENT_CATEGORIES[p]].join("\n"),
				depends_on: rule,
				mandatory_depends_on: rule,
			}
		})

		// Shown only when the Deal has more than one map for the selected type.
		const savedTypes = EVENT_LOCATION_TYPES.filter((type) => choices[type].length)
		const mapFields = savedTypes
			.filter((type) => choices[type].length > 1)
			.map((type) => {
				const rule = "eval:doc.location_type==" + JSON.stringify(type)
				return {
					fieldname: "map_" + type,
					label: "Which " + type + "?",
					fieldtype: "Select",
					options: ["", ...choices[type].map((c) => c.label)].join("\n"),
					depends_on: rule,
					mandatory_depends_on: rule,
				}
			})

		const section = (name, ...columns) => ({
			name,
			label: "",
			hideLabel: true,
			columns: columns.map((fields, i) => ({ name: name + "_" + i, fields })),
		})

		formDialog({
			title: "New Event",
			size: "2xl",
			submitLabel: "Create",
			defaults: {
				customer_name: doc.lead_name || doc.organization || "",
				customer_number: doc.mobile_no || doc.phone || "",
				location_type: savedTypes.length === 1 ? savedTypes[0] : "",
				purpose: "",
				custom_product_enquired: product,
				custom_with_ceo: 0,
				date: "",
				end_date: "",
				assigned_to: "",
				description: "",
			},
			tabs: [
				{
					name: "event_tab",
					label: "",
					sections: [
						section(
							"customer",
							[{ fieldname: "customer_name", label: "Customer Name", fieldtype: "Data", reqd: 1 }],
							[{ fieldname: "customer_number", label: "Customer Number", fieldtype: "Data", reqd: 1 }],
						),
						section(
							"place",
							[
								{
									fieldname: "location_type",
									label: "Location",
									fieldtype: "Select",
									options: ["", ...EVENT_LOCATION_TYPES].join("\n"),
									description: savedTypes.length ? "Map saved for: " + savedTypes.join(", ") : "No map saved on this Deal yet",
								},
								...mapFields,
							],
							[{ fieldname: "purpose", label: "Purpose", fieldtype: "Data" }],
						),
						section(
							"product",
							[
								{
									fieldname: "custom_product_enquired",
									label: "Product Enquired",
									fieldtype: "Select",
									options: ["", ...EVENT_PRODUCTS].join("\n"),
									reqd: 1,
								},
							],
							categoryFields,
						),
						section(
							"schedule",
							[
								{ fieldname: "date", label: "Start Date/Time", fieldtype: "Datetime", reqd: 1 },
								{ fieldname: "end_date", label: "End Date/Time", fieldtype: "Datetime", reqd: 1 },
							],
							[
								{
									fieldname: "assigned_to",
									label: "Assigned To",
									fieldtype: "Link",
									options: "User",
									reqd: 1,
									// all active users, as on Opportunity, not only CRM users
									link_filters: JSON.stringify({ name: ["not in", ["Guest", "Administrator"]], enabled: 1 }),
								},
							],
						),
						section("more", [
							{
								fieldname: "custom_with_ceo",
								label: "Called With CEO",
								fieldtype: "Check",
								depends_on: 'eval:doc.custom_product_enquired=="Homegenie Villas"',
							},
							{ fieldname: "description", label: "Description", fieldtype: "Small Text" },
						]),
					],
				},
			],
			onSubmit: (values) => this.createDealEvent(dealName, values, choices),
		})
	}

	async createDealEvent(dealName, values, choices) {
		const locationType = values.location_type || ""
		const maps = choices[locationType] || []
		const picked = maps.length > 1 ? maps.find((c) => c.label === values["map_" + locationType]) : maps[0]
		if (maps.length > 1 && !picked) {
			throw new Error("Choose which " + locationType + " location to use")
		}
		if (values.end_date <= values.date) {
			throw new Error("End time must be after the start time")
		}
		const product = values.custom_product_enquired
		const subject = [
			values.customer_name,
			values.customer_number,
			locationType,
			values.purpose,
			EVENT_SHORT_NAMES[product],
		]
			.map((v) => String(v || "").trim())
			.filter(Boolean)
			.join(" - ")

		let event
		try {
			event = await call("frappe.client.insert", {
				doc: {
					doctype: "Event",
					subject: subject,
					starts_on: values.date,
					ends_on: values.end_date,
					location: locationType,
					custom_location_type: locationType,
					custom_deal_location: picked ? picked.row.name : "",
					event_category: values[eventCategoryField(product)],
					description: values.description,
					custom_product_enquired: product,
					custom_with_ceo: product === "Homegenie Villas" && values.custom_with_ceo ? 1 : 0,
					event_type: "Public",
					reference_doctype: "CRM Deal",
					reference_docname: dealName,
					event_participants: [
						{ reference_doctype: "CRM Deal", reference_docname: dealName },
					],
				},
			})
		} catch (error) {
			// keeps the dialog open and shows the reason
			throw new Error(eventErrorText(error))
		}

		try {
			await call("frappe.desk.form.assign_to.add", {
				assign_to: [values.assigned_to],
				doctype: "Event",
				name: event.name,
			})
			toast.success("Event " + event.name + " created")
		} catch (error) {
			// the event exists, so do not let the user submit it twice
			toast.error("Event " + event.name + " created, but not assigned: " + eventErrorText(error))
		}
		await this.loadDealEvents()
	}

	// Fills the "custom_deal_events" HTML field shown in the side panel
	async loadDealEvents() {
		try {
			const events = await call("frappe.client.get_list", {
				doctype: "Event",
				filters: [
					["Event Participants", "reference_doctype", "=", "CRM Deal"],
					["Event Participants", "reference_docname", "=", this.doc.name],
				],
				fields: ["name", "subject", "event_category", "starts_on", "ends_on", "status", "_assign"],
				order_by: "`tabEvent`.starts_on desc",
				limit_page_length: 100,
			})
			const list = events || []
			const open = list.filter((e) => e.status === "Open").reverse()
			const past = list.filter((e) => e.status !== "Open")
			this.setFieldHtml(
				"custom_deal_events",
				eventGroup("Open Events", open, "No open event") + eventGroup("Past Events", past, "No past event"),
			)
		} catch (error) {
			this.setFieldHtml("custom_deal_events", "<p>Could not load events: " + eventText(eventErrorText(error)) + "</p>")
		}
	}
}
