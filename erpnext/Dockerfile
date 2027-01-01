# ERPNext v15 + HRMS (standard Frappe HR and Payroll app, v15 branch) + studio_bridge (provisioning helpers) + csd_customizations (the app the Studio writes into).
# Build context: the repository root.   docker build -f erpnext/Dockerfile .
FROM frappe/erpnext:v15
USER frappe
# HRMS is the standard, unmodified Frappe HR and Payroll app; it gives Salary Structure, Payroll Entry and Salary Slip.
RUN cd /home/frappe/frappe-bench && bench get-app --branch version-15 --skip-assets https://github.com/frappe/hrms \
 && bench build --app hrms
# India Compliance is the standard open-source Indian statutory app (GST, e-invoice, e-way bill, TDS) for ERPNext v15; unmodified, no custom code.
RUN cd /home/frappe/frappe-bench && bench get-app --branch version-15 --skip-assets https://github.com/resilient-tech/india-compliance \
 && bench build --app india_compliance
COPY --chown=frappe:frappe erpnext/apps/studio_bridge /home/frappe/frappe-bench/apps/studio_bridge
COPY --chown=frappe:frappe customizations/csd_customizations /home/frappe/frappe-bench/apps/csd_customizations
# A .pth file makes each app importable without pip or network access at build time.
RUN SP="$(/home/frappe/frappe-bench/env/bin/python -c 'import site;print(site.getsitepackages()[0])')" \
 && echo /home/frappe/frappe-bench/apps/studio_bridge > "$SP/studio_bridge.pth" \
 && echo /home/frappe/frappe-bench/apps/csd_customizations > "$SP/csd_customizations.pth" \
 && printf '%s\n' frappe erpnext hrms india_compliance studio_bridge csd_customizations > /home/frappe/frappe-bench/sites/apps.txt
# Build every app's assets once, at the end, after all apps are in place, so assets.json lists every bundle
# (india_compliance.bundle.js, hrms.bundle.js and the rest). Without this the served assets.json can miss them and
# forms that need them (Sales Invoice with India Compliance, HR forms) open blank. Fails the image build if a bundle is missing.
RUN cd /home/frappe/frappe-bench && bench build \
 && grep -q '"india_compliance.bundle.js"' sites/assets/assets.json \
 && grep -q '"hrms.bundle.js"' sites/assets/assets.json
