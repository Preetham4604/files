# king_class_reg.py
import pandas as pd
import mysql.connector
import matplotlib.pyplot as plt
import seaborn as sns
from xgboost import XGBRegressor
from sklearn.model_selection import train_test_split
from sklearn.metrics import mean_absolute_error, r2_score, classification_report, confusion_matrix
import numpy as np

# ------------------------------
# ==== DATABASE CONFIG =========
# ------------------------------
db_config = {
    "host": "localhost",
    "user": "sensor",
    "password": "strongpassword",
    "database": "trainer2"
}

# ------------------------------
# ==== LOAD DATA ===============
# ------------------------------
print("📥 Loading data from database...")
conn = mysql.connector.connect(**db_config)
df = pd.read_sql("SELECT * FROM sen12", conn)
print(f"Total rows loaded: {len(df)}")

# ------------------------------
# ==== PREPROCESSING ===========
# ------------------------------
df_cleaned = df[(df['rpm'] != 0) & (df['speed'] != 0)].copy()

# Drop unnecessary columns
df_cleaned.drop(columns=['flowin', 'flowout', 'current_available', 'predicted_mileage'], errors='ignore', inplace=True)

# ------------------------------
# ==== EDA =====================
# ------------------------------
print("\n🔍 EDA Summary:")
print(df_cleaned.describe())

plt.figure(figsize=(8,6))
sns.heatmap(df_cleaned[['speed','rpm','gear']].corr(), annot=True, cmap='coolwarm')
plt.title("Feature Correlation")
plt.tight_layout()
plt.savefig("eda_correlation.png")

# ------------------------------
# ==== SIMULATE MILEAGE TARGET (KM) ====
# ------------------------------
np.random.seed(42)
df_cleaned['mileage_target'] = (df_cleaned['speed'] * 0.04 + df_cleaned['gear'] * 0.5) + np.random.normal(0, 1, len(df_cleaned))
df_cleaned['mileage_target'] = df_cleaned['mileage_target'].clip(lower=0.1)

# ------------------------------
# ==== MODEL TRAINING ==========
# ------------------------------
X = df_cleaned[['speed','rpm','gear']]
y = df_cleaned['mileage_target']

X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)

model = XGBRegressor(
    n_estimators=300,
    learning_rate=0.05,
    max_depth=3,
    subsample=0.8,
    colsample_bytree=0.8,
    random_state=42
)
model.fit(X_train, y_train, eval_set=[(X_test,y_test)], verbose=False)

y_pred = model.predict(X_test)

# ------------------------------
# ==== REGRESSION METRICS ======
# ------------------------------
mae = mean_absolute_error(y_test, y_pred)
r2 = r2_score(y_test, y_pred)
print("\n📏 Regression Metrics")
print("----------------------------------------")
print(f"MAE : {mae:.4f} km")
print(f"R²  : {r2:.4f}")

# ------------------------------
# ==== UPDATE predicted_mileage
# ------------------------------
df_cleaned['predicted_mileage'] = 0.0
df_cleaned.iloc[1:, df_cleaned.columns.get_loc('predicted_mileage')] = model.predict(df_cleaned[['speed','rpm','gear']].iloc[1:])

print("\n📄 Data AFTER updating predicted_mileage (first 20 rows):")
print(df_cleaned.head(20))

# ------------------------------
# ==== CLASSIFICATION ==========
# ------------------------------
# Define categories: Low < median, Medium ~ median ± std, High > median+std
median_val = df_cleaned['mileage_target'].median()
std_val = df_cleaned['mileage_target'].std()

def mileage_category(x):
    if x < median_val - std_val/2:
        return "Low"
    elif x > median_val + std_val/2:
        return "High"
    else:
        return "Medium"

y_test_class = y_test.apply(mileage_category)
y_pred_class = pd.Series(y_pred).apply(mileage_category)

print("\n📊 Classification Report:")
print(classification_report(y_test_class, y_pred_class, target_names=["Low","Medium","High"]))

cm = confusion_matrix(y_test_class, y_pred_class, labels=["Low","Medium","High"])
cm_df = pd.DataFrame(cm, index=["Low","Medium","High"], columns=["Low","Medium","High"])
print("\nConfusion Matrix:")
print(cm_df)

# ------------------------------
# ==== PLOT TRAIN vs VALIDATION
# ------------------------------
plt.figure(figsize=(10,6))
plt.scatter(range(len(y_test)), y_test, label='Actual', alpha=0.7)
plt.scatter(range(len(y_test)), y_pred, label='Predicted', alpha=0.7)
plt.title("XGBoost Regression: Actual vs Predicted Mileage (km)")
plt.xlabel("Sample Index")
plt.ylabel("Mileage (km)")
plt.legend()
plt.tight_layout()
plt.savefig("train_vs_validation.png")
print("\n📊 Plot saved as train_vs_validation.png")
