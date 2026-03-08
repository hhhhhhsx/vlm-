import paramiko
ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect("10.182.99.70", username="im", password=" ", timeout=10)

# Check the ACTUAL 02_result_with_labels.xlsx from the task
script = """
import openpyxl

test_key = ('1745979503822998_1745978644645830_30_9082939B05BC0D1C0C3E6FCA52C7634EB030C633', '0000002085.290759.png')

wb = openpyxl.load_workbook('/home/im/vlm_eval/results/sample_fp8_lrb_20260302_164814/02_result_with_labels.xlsx')
ws = wb.active
print('=== ACTUAL 02_result_with_labels.xlsx ===')
print('Headers:', [c.value for c in ws[1]])

# Find the test key
print()
print('Looking for test key...')
for i, row in enumerate(ws.iter_rows(min_row=2, values_only=True)):
    bag = str(row[0]).strip() if row[0] else ''
    img = str(row[1]).strip() if row[1] else ''
    if bag == test_key[0] and img == test_key[1]:
        print(f'Found at row {i+2}:')
        for j, v in enumerate(row):
            h = ws.cell(1, j+1).value
            print(f'  {h}: {repr(v)}')
        break
else:
    print('NOT FOUND!')

# Count how many rows have non-empty human labels
print()
print('=== Counting rows with human labels ===')
total = 0
with_label = 0
for row in ws.iter_rows(min_row=2, values_only=True):
    total += 1
    # Check all columns after image_name for human label content
    for v in row[2:-1]:  # Exclude bag, image, and last col (inferenced_result)
        if v is not None and str(v).strip() and str(v).strip() != 'None':
            with_label += 1
            break
print(f'Total rows: {total}')
print(f'Rows with human labels: {with_label}')
wb.close()
"""

_, stdout, _ = ssh.exec_command("cat > /tmp/check_actual.py << 'ENDSCRIPT'\n" + script + "\nENDSCRIPT")
stdout.read()

_, stdout, stderr = ssh.exec_command("python3 /tmp/check_actual.py 2>&1")
print(stdout.read().decode(errors="replace"))

ssh.close()
