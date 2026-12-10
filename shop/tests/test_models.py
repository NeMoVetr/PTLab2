from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase

from shop.models import Product, Purchase


class ProductPurchaseTests(TestCase):
    def test_purchase_creates_order_and_decrements_stock(self):
        """Создание заказа и списание остатка"""
        product = Product.objects.create(name='Часы', price=100, stock=3)
        order = product.purchase(person='Ирина', address='Москва')

        order.refresh_from_db()
        self.assertEqual(order.product_id, product.pk)
        self.assertEqual(order.person, 'Ирина')
        self.assertEqual(order.address, 'Москва')
        self.assertEqual(product.stock, 2)
        product.refresh_from_db()
        self.assertEqual(product.stock, 2)

    def test_purchase_rejects_inactive_product(self):
        """Запрет покупки скрытого товара"""
        product = Product.objects.create(
            name='Часы', price=100, stock=2, is_active=False
        )

        with self.assertRaisesRegex(ValidationError, r'Эта модель больше не продаётся\.'):
            product.purchase(person='Ирина', address='Москва')

        product.refresh_from_db()
        self.assertEqual(product.stock, 2)
        self.assertFalse(Purchase.objects.filter(product=product).exists())

    def test_purchase_rejects_empty_stock(self):
        """Запрет покупки без остатка"""
        product = Product.objects.create(name='Часы', price=100, stock=0)

        with self.assertRaisesRegex(ValidationError, r'Товар закончился\. Покупка невозможна\.'):
            product.purchase(person='Ирина', address='Москва')

        product.refresh_from_db()
        self.assertEqual(product.stock, 0)
        self.assertFalse(Purchase.objects.filter(product=product).exists())
