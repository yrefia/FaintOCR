"""Offline demo sample, its annotation fixture and local explanations."""

# User-supplied annotation fixture; explanatory text is local demo data only.
SAMPLE = 'Only by calling our cherished assumptions into question can we approach the truth with intellectual humility.'
DEMO = {
    'sentences': [
        {
            'source': 'Only by calling our cherished assumptions into question can we approach the truth '
            'with intellectual humility.',
            'annotated': '<#S1>Only by <#E1>calling our <#W1>cherished</#W1> <#W2>assumptions</#W2> into '
            'question</#E1> can we</#S1> approach the truth with <#W3>intellectual</#W3> '
            '<#W4>humility</#W4>.',
            'annotations': [
                {
                    'id': 'S1',
                    'category': 'Inversion',
                    'canonical': 'Only <Adverbial> <Auxiliary> <Subject>',
                    'preview': {
                        'pos': 'Only + 状语置于句首的部分倒装',
                        'zh': '助动词或情态动词移到主语前',
                    },
                },
                {
                    'id': 'E1',
                    'category': 'Idioms & Conventional Expressions',
                    'canonical': 'call <Object> into question',
                    'preview': {
                        'zh': '质疑',
                        'en': 'to cast doubt on something',
                    },
                },
                {
                    'id': 'W1',
                    'category': 'Beyond Top 2000',
                    'canonical': 'cherish',
                    'preview': {
                        'ipa': '/ˈtʃɛrɪʃ/',
                        'pos': 'v. [T]',
                        'zh': '珍视',
                        'en': 'to hold something dear',
                    },
                },
                {
                    'id': 'W2',
                    'category': 'Beyond Top 2000',
                    'canonical': 'assumption',
                    'preview': {
                        'ipa': '/əˈsʌmpʃən/',
                        'pos': 'n. [C]',
                        'zh': '假设',
                        'en': 'a belief accepted without proof',
                    },
                },
                {
                    'id': 'W3',
                    'category': 'Beyond Top 2000',
                    'canonical': 'intellectual',
                    'preview': {
                        'ipa': '/ˌɪntəˈlɛktʃuəl/',
                        'pos': 'adj.',
                        'zh': '智力的，思维的',
                        'en': 'related to thinking and reasoning',
                    },
                },
                {
                    'id': 'W4',
                    'category': 'Beyond Top 2000',
                    'canonical': 'humility',
                    'preview': {
                        'ipa': '/hjuːˈmɪləti/',
                        'pos': 'n. [U]',
                        'zh': '谦逊',
                        'en': 'a modest view of your own importance',
                    },
                },
            ],
        }
    ]
}

DEMO_DETAILS = (
    {
        'grammar': {
            'name': 'Only + 状语置于句首的部分倒装',
            'rule': '强调必要条件时，把情态动词或助动词放在主语前。本句中 we can approach 变成 can we approach。',
            'pattern': 'Only by doing sth + can + 主语 + 动词原形',
            'examples': [
                {'en': 'Only by listening can we understand.', 'zh': '只有倾听，我们才能理解。'},
                {'en': 'Only by working together can we finish on time.', 'zh': '只有合作，我们才能按时完成。'},
            ],
        }
    },
    {
        'sense': {
            'ipa': '/kɑːl … ˈɪntə ˈkwɛstʃən/',
            'pos': 'idiom',
            'zh': '使人质疑某事的真实性或可靠性',
            'en': 'to make people doubt whether something is true or reliable',
            'phrases': [{'en': 'call sth into question', 'zh': '质疑某事'}],
            'examples': [
                {'en': 'The findings call his theory into question.', 'zh': '这些发现让人质疑他的理论。'},
                {'en': 'A single error called the results into question.', 'zh': '一处错误就让结果受到质疑。'},
            ],
        }
    },
    {
        'sense': {
            'ipa': '/ˈtʃɛrɪʃ/',
            'pos': 'v. [T]',
            'zh': '珍视，珍爱（信念或回忆等）',
            'en': 'to value a belief, memory or possession deeply',
            'phrases': [{'en': 'cherish a belief', 'zh': '珍视一种信念'}],
            'examples': [
                {'en': 'We questioned our most cherished beliefs.', 'zh': '我们反思了自己最看重的信念。'},
                {'en': 'She cherished the letters he sent her.', 'zh': '她珍藏着他寄来的信。'},
            ],
        }
    },
    {
        'sense': {
            'ipa': '/əˈsʌmpʃən/',
            'pos': 'n. [C]',
            'zh': '假设，未经证实的看法',
            'en': 'a belief you accept as true without checking it',
            'phrases': [{'en': 'make an assumption about sth', 'zh': '对某事作出假设'}],
            'examples': [
                {'en': 'We tested our assumptions.', 'zh': '我们检验了自己的假设。'},
                {'en': 'I packed on the assumption that it would rain.', 'zh': '我按会下雨的情况收拾了行李。'},
            ],
        }
    },
    {
        'sense': {
            'ipa': '/ˌɪntəˈlɛktʃuəl/',
            'pos': 'adj.',
            'zh': '与思考、学习或推理有关的',
            'en': 'related to thinking, learning or reasoning',
            'phrases': [{'en': 'intellectual curiosity', 'zh': '求知欲'}],
            'examples': [
                {'en': 'The job demands intellectual curiosity.', 'zh': '这份工作要求有求知欲。'},
                {'en': 'Chess is an intellectual challenge.', 'zh': '下棋是一项智力挑战。'},
            ],
        }
    },
    {
        'sense': {
            'ipa': '/hjuːˈmɪləti/',
            'pos': 'n. [U]',
            'zh': '谦逊，谦虚',
            'en': 'the quality of being modest about your abilities or importance',
            'phrases': [{'en': 'show humility', 'zh': '表现出谦逊'}],
            'examples': [
                {'en': 'It takes humility to admit a mistake.', 'zh': '承认错误需要谦逊。'},
                {'en': 'She accepted the award with humility.', 'zh': '她谦逊地接受了这项荣誉。'},
            ],
        }
    },
)
