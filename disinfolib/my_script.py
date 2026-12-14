from disinfolib import TextAnalyzer

# Створюємо аналізатор
analyzer = TextAnalyzer()

# Аналізуємо текст
result = analyzer.analyze("Вороги знищать усіх! Небезпека для кожного!")

# Результат
print(f"Score: {result.score:.2f}")
print(f"Дезінформація: {result.is_disinformation}")
print(f"Мова: {result.language}")
print(f"Техніки: {result.technique_names}")