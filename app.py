from flask import Flask, render_template, request
import pandas as pd
import os
import re

app = Flask(__name__)

UPLOAD_FOLDER = "uploads"
OUTPUT_FOLDER = "output"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(OUTPUT_FOLDER, exist_ok=True)


# ------------------ Helpers ------------------

def extract_partner_pin(text):
    if pd.isna(text):
        return pd.NA
    m = re.search(r"\b(\d{9})\b", str(text))
    return m.group(1) if m else pd.NA


# ------------------ Route ------------------

@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "POST":
        stmt_file = request.files["statement"]
        sett_file = request.files["settlement"]

        stmt_path = os.path.join(UPLOAD_FOLDER, stmt_file.filename)
        sett_path = os.path.join(UPLOAD_FOLDER, sett_file.filename)

        stmt_file.save(stmt_path)
        sett_file.save(sett_path)

        # ================= STATEMENT FILE =================
        stmt = pd.read_excel(stmt_path)

        # Delete rows 1–9 and 11 (0-based indexing)
        stmt = stmt.drop(index=list(range(0, 9)) + [10], errors="ignore").reset_index(drop=True)

        # Extract PartnerPin from Description (Column D)
        stmt["PartnerPin"] = stmt.iloc[:, 3].apply(extract_partner_pin)

        # Drop rows without PartnerPin
        stmt = stmt.dropna(subset=["PartnerPin"])

        # Identify duplicates
        stmt["IsDuplicate"] = stmt.duplicated("PartnerPin", keep=False)

        # Reconciliation tagging
        stmt["ReconcileFlag"] = "Should Reconcile"
        stmt.loc[stmt.iloc[:, 1] == "Dollar Received", "ReconcileFlag"] = "Should Not Reconcile"

        # ================= SETTLEMENT FILE =================
        sett = pd.read_excel(sett_path)

        # Delete rows 1 and 2
        sett = sett.drop(index=[0, 1], errors="ignore").reset_index(drop=True)

        # Extract PartnerPin from Column D
        sett["PartnerPin"] = sett.iloc[:, 3].astype(str).str.extract(r"(\d{9})")

        sett = sett.dropna(subset=["PartnerPin"])

        # Duplicate check
        sett["IsDuplicate"] = sett.duplicated("PartnerPin", keep=False)

        sett["ReconcileFlag"] = "Should Reconcile"

        # Estimated Amount (USD) = K / M
        payout_amt = pd.to_numeric(sett.iloc[:, 10], errors="coerce")
        api_rate = pd.to_numeric(sett.iloc[:, 12], errors="coerce")
        sett["EstimatedAmountUSD"] = payout_amt / api_rate.replace(0, pd.NA)

        # ================= MATCHING =================
        stmt_recon = stmt[stmt["ReconcileFlag"] == "Should Reconcile"]
        sett_recon = sett[sett["ReconcileFlag"] == "Should Reconcile"]


        merged = stmt_recon.merge(
            sett_recon,
            on="PartnerPin",
            how="outer",
            indicator=True,
            suffixes=("_stmt", "_sett")
        )

        def label(row):
            if row["_merge"] == "both":
                return "Present in Both"
            elif row["_merge"] == "left_only":
                return "Not Present in Settlement File but Present in Partner Statement File"
            else:
                return "Present in Settlement File but not in Partner Statement File"

        merged["FinalStatus"] = merged.apply(label, axis=1)

        # Save output
        output_path = os.path.join(OUTPUT_FOLDER, "final_result.xlsx")
        merged.to_excel(output_path, index=False)

        return render_template(
            "index.html",
            success=True,
            tables=merged[["PartnerPin", "FinalStatus"]].head(50).to_html(index=False)
        )

    return render_template("index.html", success=False)

if __name__ == "__main__":
    app.run()

