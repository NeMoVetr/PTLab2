from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import Client, TestCase
from django.urls import reverse

from shop.forms import PurchaseForm
from shop.models import Product, Purchase


class StockTests(TestCase):
    def setUp(self):
        Product.objects.all().delete()
        self.product = Product.objects.create(name='Часы', brand='Patek Philippe', price=650000, stock=2)
        self.data = {'person': 'Иван', 'address': 'Москва, ул. Мира, 1'}

    def test_purchase_decrements_stock_and_records_order(self):
        """Списание остатка и запись заказа"""
        purchase = self.product.purchase(**self.data)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 1)
        self.assertEqual(purchase.product, self.product)
        self.assertEqual(purchase.person, self.data['person'])
        self.assertEqual(purchase.address, self.data['address'])
        self.assertIsNotNone(purchase.date)

    def test_last_item_and_repeated_purchase(self):
        """Покупка последней единицы"""
        self.product.stock = 1
        self.product.save()
        self.product.purchase(**self.data)
        with self.assertRaises(ValidationError):
            self.product.purchase(**self.data)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 0)
        self.assertEqual(Purchase.objects.count(), 1)

    def test_stale_product_cannot_buy_sold_item(self):
        """Проверка актуального остатка"""
        Product.objects.filter(pk=self.product.pk).update(stock=0)
        with self.assertRaises(ValidationError):
            self.product.purchase(**self.data)
        self.assertFalse(Purchase.objects.exists())

    def test_invalid_customer_does_not_change_stock(self):
        """Неверные данные покупателя"""
        with self.assertRaises(ValidationError):
            self.product.purchase(person='', address='')
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 2)
        self.assertFalse(Purchase.objects.exists())

    def test_database_rejects_negative_stock(self):
        """Запрет отрицательного остатка"""
        with self.assertRaises(IntegrityError), transaction.atomic():
            Product.objects.filter(pk=self.product.pk).update(stock=-1)

    def test_form_rejects_missing_whitespace_and_long_values(self):
        """Проверка обязательности и длины полей"""
        for data in ({}, {'person': '   ', 'address': '   '},
                     {'person': 'x' * 201, 'address': 'x' * 201}):
            with self.subTest(data=data):
                form = PurchaseForm(data=data, product=self.product)
                self.assertFalse(form.is_valid())
        self.assertFalse(Purchase.objects.exists())

    def test_form_rejects_out_of_stock(self):
        """Ошибка формы при нулевом остатке"""
        self.product.stock = 0
        form = PurchaseForm(data=self.data, product=self.product)
        self.assertFalse(form.is_valid())
        self.assertTrue(form.non_field_errors())


    def test_empty_catalog(self):
        """Сообщение о пустом каталоге"""
        Product.objects.all().delete()
        self.assertContains(self.client.get(reverse('index')), 'Пока нет товаров')

    def test_catalog_disables_sold_product(self):
        """Кнопка для распроданного товара"""
        self.product.stock = 0
        self.product.save()
        response = self.client.get(reverse('index'))
        self.assertContains(response, 'Нет в наличии')
        self.assertNotContains(response, f'href="{reverse("buy", args=[self.product.pk])}"')

    def test_get_form_does_not_buy(self):
        """Открытие формы без покупки"""
        response = self.client.get(reverse('buy', args=[self.product.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="person"')
        self.assertFalse(Purchase.objects.exists())

    def test_post_purchase_redirect_and_refresh(self):
        """Покупка, переход и обновление страницы"""
        response = self.client.post(reverse('buy', args=[self.product.pk]), self.data, follow=True)
        self.assertRedirects(response, reverse('index'))
        self.assertNotContains(response, 'Спасибо за покупку')
        self.client.get(reverse('index'))
        self.assertEqual(Purchase.objects.count(), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 1)

    def test_invalid_post_preserves_values_and_stock(self):
        """Сохранение ввода и остатка при ошибке"""
        response = self.client.post(reverse('buy', args=[self.product.pk]), {'person': 'Иван'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="Иван"')
        self.assertTrue(response.context['form'].errors)
        self.assertFalse(Purchase.objects.exists())
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 2)

    def test_sold_product_get_and_post(self):
        """Форма для распроданного товара"""
        self.product.stock = 0
        self.product.save()
        url = reverse('buy', args=[self.product.pk])
        for response in (self.client.get(url), self.client.post(url, self.data)):
            self.assertContains(response, 'Покупка невозможна')
            self.assertContains(response, 'disabled')
        self.assertFalse(Purchase.objects.exists())

    def test_stock_is_rechecked_after_form_validation(self):
        """Товар закончился после валидации"""
        form = PurchaseForm(data=self.data, product=self.product)
        self.assertTrue(form.is_valid(), form.errors)
        Product.objects.filter(pk=self.product.pk).update(stock=0)

        with self.assertRaisesMessage(ValidationError, 'Покупка невозможна'):
            form.save()
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 0)
        self.assertFalse(Purchase.objects.exists())

    def test_unknown_product_returns_404(self):
        """Ошибка 404 для неизвестного товара"""
        for method in (self.client.get, self.client.post):
            self.assertEqual(method(reverse('buy', args=[999999])).status_code, 404)

    def test_inactive_product_is_hidden_and_cannot_be_bought(self):
        """Скрытие неактивного товара"""
        self.product.name = 'OLD-WATCH-123'
        self.product.is_active = False
        self.product.save()
        self.assertNotContains(self.client.get(reverse('index')), self.product.name)
        self.assertEqual(self.client.get(reverse('buy', args=[self.product.pk])).status_code, 404)
        self.assertFalse(Purchase.objects.exists())

    def test_post_cannot_replace_url_product(self):
        """Выбор товара по URL"""
        other = Product.objects.create(name='Сумка', price=500000, stock=5)
        self.client.post(reverse('buy', args=[self.product.pk]), {**self.data, 'product': other.pk})
        self.assertEqual(Purchase.objects.get().product, self.product)
        other.refresh_from_db()
        self.assertEqual(other.stock, 5)

    def test_unsupported_methods(self):
        """Запрет неподдерживаемых HTTP-методов."""
        self.assertEqual(self.client.post(reverse('index')).status_code, 405)
        self.assertEqual(self.client.put(reverse('buy', args=[self.product.pk])).status_code, 405)
